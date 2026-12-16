package com.asterway;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.asterway.agent.dto.AgentPlanCommitDTO;
import com.asterway.agent.service.AgentPlanCommitService;
import com.asterway.agent.vo.AgentPlanCommitVO;
import com.asterway.common.exception.BusinessException;
import com.asterway.common.security.AccountPrincipal;
import com.asterway.goal.service.GoalService;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** Runs against CLI-initialized PostgreSQL and the production MyBatis mappers and write ports. */
@SpringBootTest(properties = {
    "spring.sql.init.mode=never",
    "spring.data.redis.host=127.0.0.1",
    "spring.data.redis.port=56387",
    "asterway.execution.scan-delay-ms=3600000",
    "asterway.agent.internal-key=isolated-agent-service-test-key-00000",
    "asterway.security.jwt-secret=isolated-transaction-test-key-00000000000000000"
})
@EnabledIfEnvironmentVariable(
    named = "ASTERWAY_IT_JDBC_URL",
    matches = "jdbc:postgresql://127\\.0\\.0\\.1:[0-9]+/asterway_it_[a-z0-9_]+")
class GrowthPostgresTest {
    private static final Set<String> PERMISSIONS = Set.of(
            "agent:workflow:manage", "goal:goal:create", "goal:goal:read",
            "stage:stage:create", "task:task:create");
    private static final String PLAN = """
        {"dailyPlans":[],"goal":{"clientKey":"goal","title":"Practice"},
        "habits":[],"intent":"COMPREHENSIVE_PLAN",
        "stages":[{"clientKey":"stage","goalKey":"goal","title":"Prepare"}],
        "taskAssignments":[],"tasks":[{"clientKey":"task","title":"Read","stageKey":"stage"}],
        "weeklyPlans":[]}
        """;

    @Autowired private AgentPlanCommitService commits;
    @Autowired private GoalService goals;
    @Autowired private ObjectMapper json;
    @Autowired private JdbcTemplate jdbc;

    private long owner;
    private long stranger;

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry properties) {
        properties.add("spring.datasource.url", () -> System.getenv("ASTERWAY_IT_JDBC_URL"));
        properties.add("spring.datasource.username", () -> System.getenv("ASTERWAY_IT_DB_USER"));
        properties.add("spring.datasource.password", () -> System.getenv("ASTERWAY_IT_DB_PASSWORD"));
    }

    @BeforeEach
    void createUsers() {
        assertThat(jdbc.queryForObject("SELECT current_database()", String.class))
                .startsWith("asterway_it_");
        jdbc.update("UPDATE identity_permission SET is_enabled=true WHERE code=? AND NOT is_enabled", "agent:workflow:manage");
        owner = user();
        stranger = user();
        authenticate(owner);
    }

    @AfterEach
    void clearAuthentication() {
        SecurityContextHolder.clearContext();
    }

    @Test
    void concurrentConfirmationCreatesOneBusinessGraphAndReplaysTheSameResult() throws Exception {
        AgentPlanCommitDTO request = confirmedPlan(PLAN, false);
        var ready = new CountDownLatch(2);
        var submit = new CountDownLatch(1);
        var workers = Executors.newFixedThreadPool(2);
        try {
            var first = workers.submit(() -> concurrentCommit(request, ready, submit));
            var second = workers.submit(() -> concurrentCommit(request, ready, submit));
            assertThat(ready.await(10, TimeUnit.SECONDS)).isTrue();
            submit.countDown();
            var result = first.get(20, TimeUnit.SECONDS);
            assertThat(second.get(20, TimeUnit.SECONDS).commitId()).isEqualTo(result.commitId());
            assertThat(commits.commit(request).result()).isEqualTo(result.result());
            assertThat(result.status()).isEqualTo("SUCCEEDED");
            assertThat(count("goal", owner)).isEqualTo(1);
            assertThat(count("stage", owner)).isEqualTo(1);
            assertThat(count("task", owner)).isEqualTo(1);
            assertThat(jdbc.queryForObject("""
                    SELECT count(*) FROM goal g JOIN stage s ON s.goal_id=g.id
                    JOIN task t ON t.stage_id=s.id
                    WHERE g.user_id=? AND s.user_id=g.user_id AND t.user_id=g.user_id
                    """, Long.class, owner)).isEqualTo(1L);
            assertThat(jdbc.queryForObject("SELECT attempts FROM agent.plan_commit WHERE idempotency_key=?",
                    Integer.class, request.idempotencyKey())).isEqualTo(1);
        } finally {
            submit.countDown();
            workers.shutdownNow();
        }
    }

    @Test
    void rollsBackGoalWhenStageWriteFailsAndRetainsFailureForRetry() throws Exception {
        AgentPlanCommitDTO request = confirmedPlan(PLAN.replace("\"Prepare\"", "\"   \""), false);
        assertThatThrownBy(() -> commits.commit(request)).isInstanceOf(BusinessException.class).hasMessageContaining("阶段名称");
        assertThat(count("goal", owner)).isZero();
        assertThat(count("stage", owner)).isZero();
        assertThat(count("task", owner)).isZero();
        assertThat(jdbc.queryForObject("SELECT status FROM agent.plan_commit WHERE idempotency_key=?",
                String.class, request.idempotencyKey())).isEqualTo("FAILED");
    }

    @Test
    void rejectsExpiredAndChangedConfirmationsBeforeBusinessWrites() throws Exception {
        AgentPlanCommitDTO expired = confirmedPlan(PLAN, true);
        assertThatThrownBy(() -> commits.commit(expired)).isInstanceOfSatisfying(
                BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
        AgentPlanCommitDTO older = confirmedPlan(PLAN, false);
        jdbc.update("UPDATE agent.workflow_run SET latest_plan_version_id=NULL WHERE id=?", older.runId());
        assertThatThrownBy(() -> commits.commit(older)).isInstanceOfSatisfying(
                BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
        assertThat(count("goal", owner)).isZero();
        assertThat(count("agent.plan_commit", owner)).isZero();
    }

    @Test
    void anotherUserCannotSubmitTheConfirmationOrReadTheGoal() throws Exception {
        AgentPlanCommitDTO request = confirmedPlan(PLAN, false);
        authenticate(stranger);
        assertThatThrownBy(() -> commits.commit(request)).isInstanceOfSatisfying(
                BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(404));
        authenticate(owner);
        commits.commit(request);
        long goal = jdbc.queryForObject("SELECT id FROM goal WHERE user_id=?", Long.class, owner);
        authenticate(stranger);
        assertThatThrownBy(() -> goals.get(goal)).isInstanceOfSatisfying(
                BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(404));
        assertThat(count("goal", stranger)).isZero();
    }

    private AgentPlanCommitVO concurrentCommit(AgentPlanCommitDTO request, CountDownLatch ready,
            CountDownLatch submit) throws InterruptedException {
        authenticate(owner);
        try {
            ready.countDown();
            if (!submit.await(10, TimeUnit.SECONDS)) {
                throw new IllegalStateException("Timed out waiting for both requests");
            }
            return commits.commit(request);
        } finally {
            SecurityContextHolder.clearContext();
        }
    }

    private long user() {
        String name = "It" + UUID.randomUUID().toString().replace("-", "").substring(0, 20);
        long id = jdbc.queryForObject("""
                INSERT INTO identity_user(username,password_hash,nickname,time_zone)
                VALUES (?,'$argon2id$fixture',?,'UTC') RETURNING id
                """, Long.class, name, name);
        jdbc.update("INSERT INTO identity_user_role (user_id,role_id) SELECT ?,id FROM identity_role WHERE code='USER'", id);
        return id;
    }

    private long count(String table, long userId) {
        return jdbc.queryForObject("SELECT count(*) FROM " + table + " WHERE user_id=?", Long.class, userId);
    }

    private void authenticate(long userId) {
        var principal = new AccountPrincipal(userId, "integration", false, 0L,
                Set.of("USER"), PERMISSIONS, "integration-session");
        SecurityContextHolder.getContext()
                .setAuthentication(new UsernamePasswordAuthenticationToken(principal, null, List.of()));
    }

    private AgentPlanCommitDTO confirmedPlan(String body, boolean expired) throws Exception {
        JsonNode snapshot = json.readTree(body);
        long conversation = jdbc.queryForObject(
                "INSERT INTO agent.conversation(user_id) VALUES (?) RETURNING id", Long.class, owner);
        long run = jdbc.queryForObject("""
                INSERT INTO agent.workflow_run (user_id,conversation_id,intent,status,created_at,updated_at,confirmed_at,expires_at)
                VALUES (?,?,'COMPREHENSIVE_PLAN','CONFIRMED',now()-interval '2 days',now(),
                    now()-interval '2 days',now()+make_interval(days=>?)) RETURNING id
                """, Long.class, owner, conversation, expired ? -1 : 1);
        long plan = jdbc.queryForObject("""
                INSERT INTO agent.plan_version (run_id,user_id,version_no,status,summary,snapshot,
                    confirmation_token,created_at,updated_at,confirmed_at,expires_at)
                VALUES (?,?,1,'CONFIRMED','integration',?::jsonb,repeat('a',64),now()-interval '2 days',
                    now(),now()-interval '2 days',now()+make_interval(days=>?)) RETURNING id
                """, Long.class, run, owner, snapshot.toString(), expired ? -1 : 1);
        jdbc.update("UPDATE agent.workflow_run SET latest_plan_version_id=? WHERE id=?", plan, run);
        String canonical = json.writer().with(SerializationFeature.ORDER_MAP_ENTRIES_BY_KEYS)
                .writeValueAsString(json.convertValue(snapshot, Object.class));
        String hash = sha256(canonical);
        return new AgentPlanCommitDTO(run, plan, sha256(run + ":" + plan + ":" + hash), hash, snapshot);
    }

    private static String sha256(String value) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.UTF_8)));
    }
}
