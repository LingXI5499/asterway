package com.asterway.agent.service.impl;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.asterway.agent.dto.AgentPlanCommitDTO;
import com.asterway.agent.mapper.PlanCommitMapper;
import com.asterway.agent.vo.AgentPlanCommitVO;
import com.asterway.common.exception.BusinessException;
import com.asterway.common.integration.PlanWritePort;
import com.asterway.common.security.AccountPrincipal;
import com.asterway.common.utils.GrowthContextUtils;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

/**
 * 计划提交服务契约测试：覆盖所有权、确认版本、幂等重放、事务回滚与失败记录。
 *
 * <p>本类只使用 mock 边界，不证明真实数据库事务；真实库验证见同名集成测试，需显式配置独立测试库后才运行。
 */
class AgentPlanCommitServiceImplTest {

  private static final long USER_ID = 42L;
  private static final long RUN_ID = 9001L;
  private static final long PLAN_VERSION_ID = 7L;

  private static final String SNAPSHOT_JSON =
      "{\"dailyPlans\":[],\"habits\":[{\"clientKey\":\"h1\",\"name\":\"阅读\"}],"
          + "\"intent\":\"HABIT_PLAN\",\"stages\":[],\"taskAssignments\":[],\"tasks\":[],"
          + "\"weeklyPlans\":[]}";

  private final ObjectMapper objectMapper = new ObjectMapper();

  private PlanCommitMapper mapper;
  private PlanCommitFailureRecorder failureRecorder;
  private GrowthContextUtils context;
  private PlatformTransactionManager transactionManager;
  private PlanWritePort habitPort;
  private AgentPlanCommitServiceImpl service;

  private String requestHash;
  private String idempotencyKey;

  @BeforeEach
  void setUp() throws Exception {
    mapper = mock(PlanCommitMapper.class);
    failureRecorder = mock(PlanCommitFailureRecorder.class);
    context = mock(GrowthContextUtils.class);
    transactionManager = mock(PlatformTransactionManager.class);
    habitPort = mock(PlanWritePort.class);
    when(transactionManager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
    when(habitPort.domain()).thenReturn("habit");
    when(habitPort.write(any(), any())).thenReturn(objectMapper.readTree("{\"id\":\"501\"}"));
    service =
        new AgentPlanCommitServiceImpl(
            mapper,
            failureRecorder,
            objectMapper,
            List.of(habitPort),
            context,
            transactionManager);
    requestHash = sha256(SNAPSHOT_JSON);
    idempotencyKey = sha256(RUN_ID + ":" + PLAN_VERSION_ID + ":" + requestHash);
    authenticate();
  }

  @AfterEach
  void tearDown() {
    SecurityContextHolder.clearContext();
  }

  @Test
  @DisplayName("快照摘要不一致时拒绝提交且不进入业务写入")
  void rejectsSnapshotWithWrongHash() {
    AgentPlanCommitDTO dto =
        new AgentPlanCommitDTO(RUN_ID, PLAN_VERSION_ID, idempotencyKey, "0".repeat(64), snapshot());

    assertThatThrownBy(() -> service.commit(dto))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));

    verify(habitPort, never()).write(any(), any());
    verify(transactionManager, never()).commit(any());
  }

  @Test
  @DisplayName("幂等键属于其他用户时不泄露记录并返回未找到")
  void rejectsForeignIdempotencyRecord() {
    Map<String, Object> row = succeededRow(USER_ID + 1);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(row);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(404));

    verify(habitPort, never()).write(any(), any());
  }

  @Test
  @DisplayName("同一幂等键但方案版本不同时按冲突拒绝")
  void rejectsIdempotencyRecordWithDifferentVersion() {
    Map<String, Object> row = succeededRow(USER_ID);
    row.put("plan_version_id", PLAN_VERSION_ID + 1);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(row);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
  }

  @Test
  @DisplayName("找不到属于当前用户的已确认方案时返回未找到，防止跨用户写入")
  void rejectsMissingConfirmedPlan() {
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(null);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(404));

    verify(habitPort, never()).write(any(), any());
  }

  @Test
  @DisplayName("确认版本已被修订时拒绝过期提交")
  void rejectsStalePlanVersion() {
    Map<String, Object> confirmed = confirmedRow();
    confirmed.put("latest_plan_version_id", PLAN_VERSION_ID + 1);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmed);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
  }

  @Test
  @DisplayName("方案已过期时拒绝提交")
  void rejectsExpiredPlan() {
    Map<String, Object> confirmed = confirmedRow();
    confirmed.put("expired", true);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmed);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
  }

  @Test
  @DisplayName("提交内容与用户确认时的快照不一致时拒绝")
  void rejectsSnapshotDifferentFromConfirmed() throws Exception {
    String changedSnapshot = SNAPSHOT_JSON.replace("阅读", "跑步");
    String changedHash = sha256(changedSnapshot);
    Map<String, Object> confirmed = confirmedRow();
    when(mapper.findByKeyForUpdate(sha256(RUN_ID + ":" + PLAN_VERSION_ID + ":" + changedHash)))
        .thenReturn(null);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmed);

    AgentPlanCommitDTO changed =
        new AgentPlanCommitDTO(
            RUN_ID,
            PLAN_VERSION_ID,
            sha256(RUN_ID + ":" + PLAN_VERSION_ID + ":" + changedHash),
            changedHash,
            objectMapper.readTree(changedSnapshot));

    assertThatThrownBy(() -> service.commit(changed))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));
  }

  @Test
  @DisplayName("已成功的幂等记录直接返回缓存结果，不重复创建业务数据")
  void replaysSucceededCommitWithoutWriting() {
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(succeededRow(USER_ID));

    AgentPlanCommitVO result = service.commit(dto());

    assertThat(result.commitId()).isEqualTo("77");
    assertThat(result.status()).isEqualTo("SUCCEEDED");
    assertThat(result.result().path("habitIds").get(0).asText()).isEqualTo("501");
    verify(habitPort, never()).write(any(), any());
    verify(mapper, never()).markRunning(anyLong(), anyInt());
  }

  @Test
  @DisplayName("同一方案正在提交时返回冲突而不是并发写入")
  void rejectsRunningCommit() {
    Map<String, Object> row = baseRow(USER_ID);
    row.put("status", "RUNNING");
    row.put("attempts", 1);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null, row);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmedRow());

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));

    verify(habitPort, never()).write(any(), any());
  }

  @Test
  @DisplayName("提交尝试次数用尽后拒绝继续重试")
  void rejectsExhaustedAttempts() {
    Map<String, Object> row = baseRow(USER_ID);
    row.put("status", "FAILED");
    row.put("attempts", 10);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null, row);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmedRow());

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));

    verify(habitPort, never()).write(any(), any());
  }

  @Test
  @DisplayName("抢占提交状态失败时按冲突返回，不执行业务写入")
  void rejectsWhenMarkRunningLosesRace() {
    Map<String, Object> row = baseRow(USER_ID);
    row.put("status", "FAILED");
    row.put("attempts", 1);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null, row);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmedRow());
    when(mapper.markRunning(77L, 10)).thenReturn(0);

    assertThatThrownBy(() -> service.commit(dto()))
        .isInstanceOfSatisfying(BusinessException.class, error -> assertThat(error.getStatus()).isEqualTo(409));

    verify(habitPort, never()).write(any(), any());
  }

  @Test
  @DisplayName("业务写入失败时事务回滚并记录失败，不标记成功")
  void rollsBackAndRecordsFailureWhenBusinessWriteFails() {
    Map<String, Object> row = baseRow(USER_ID);
    row.put("status", "PENDING");
    row.put("attempts", 0);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null, row);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmedRow());
    when(mapper.markRunning(77L, 10)).thenReturn(1);
    when(habitPort.write(any(), any())).thenThrow(new IllegalStateException("数据库写入失败"));

    assertThatThrownBy(() -> service.commit(dto())).isInstanceOf(IllegalStateException.class);

    verify(transactionManager).rollback(any());
    verify(transactionManager, never()).commit(any());
    verify(mapper, never()).markSucceeded(anyLong(), anyString());
    verify(failureRecorder).record(any(), eq(USER_ID), eq("PLAN_COMMIT_FAILED"), anyString());
  }

  @Test
  @DisplayName("正常提交在事务内只创建一次业务数据并标记成功")
  void commitsHabitPlanOnce() {
    Map<String, Object> row = baseRow(USER_ID);
    row.put("status", "PENDING");
    row.put("attempts", 0);
    when(mapper.findByKeyForUpdate(idempotencyKey)).thenReturn(null, row);
    when(mapper.findConfirmedPlan(USER_ID, RUN_ID, PLAN_VERSION_ID)).thenReturn(confirmedRow());
    when(mapper.markRunning(77L, 10)).thenReturn(1);
    when(mapper.markSucceeded(eq(77L), anyString())).thenReturn(1);

    AgentPlanCommitVO result = service.commit(dto());

    assertThat(result.status()).isEqualTo("SUCCEEDED");
    assertThat(result.result().path("habitIds")).hasSize(1);
    verify(habitPort).write(eq(PlanWritePort.Action.CREATE), any());
    verify(transactionManager).commit(any());
    verify(mapper).insert(any());
  }

  private void authenticate() {
    AccountPrincipal principal =
        new AccountPrincipal(
            USER_ID,
            "tester",
            false,
            1L,
            Set.of("USER"),
            Set.of("agent:workflow:manage"),
            "session-1");
    SecurityContextHolder.getContext()
        .setAuthentication(new UsernamePasswordAuthenticationToken(principal, null, List.of()));
  }

  private AgentPlanCommitDTO dto() {
    try {
      return new AgentPlanCommitDTO(
          RUN_ID, PLAN_VERSION_ID, idempotencyKey, requestHash, snapshot());
    } catch (Exception error) {
      throw new IllegalStateException(error);
    }
  }

  private com.fasterxml.jackson.databind.JsonNode snapshot() {
    try {
      return objectMapper.readTree(SNAPSHOT_JSON);
    } catch (Exception error) {
      throw new IllegalStateException(error);
    }
  }

  private Map<String, Object> confirmedRow() {
    Map<String, Object> confirmed = new HashMap<>();
    confirmed.put("plan_status", "CONFIRMED");
    confirmed.put("run_status", "CONFIRMED");
    confirmed.put("latest_plan_version_id", PLAN_VERSION_ID);
    confirmed.put("expired", false);
    confirmed.put("snapshot_json", SNAPSHOT_JSON);
    return confirmed;
  }

  private Map<String, Object> baseRow(long ownerId) {
    Map<String, Object> row = new HashMap<>();
    row.put("id", 77L);
    row.put("user_id", ownerId);
    row.put("run_id", RUN_ID);
    row.put("plan_version_id", PLAN_VERSION_ID);
    row.put("request_hash", requestHash);
    row.put("result_json", "{}");
    return row;
  }

  private Map<String, Object> succeededRow(long ownerId) {
    Map<String, Object> row = baseRow(ownerId);
    row.put("status", "SUCCEEDED");
    row.put("attempts", 1);
    row.put("result_json", "{\"habitIds\":[\"501\"]}");
    return row;
  }

  private static String sha256(String value) {
    try {
      return HexFormat.of()
          .formatHex(
              MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
    } catch (Exception error) {
      throw new IllegalStateException(error);
    }
  }
}