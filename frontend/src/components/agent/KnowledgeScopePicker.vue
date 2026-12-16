<!-- 会话选择保存到服务端，发送消息时还会复制一份范围，避免生成中被后续选择改变。 -->
<script setup>
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { canGrow } from "../../api/growth";
import { workspaceApi } from "../../api/agentWorkspace";
import { agentApi } from "../../api/agent";

const props = defineProps({ conversation: Object, modelValue: { type: Array, default: () => [] }, loading: Boolean });
const emit = defineEmits(["update:modelValue", "saved"]);
const open = ref(false), bases = ref([]), selected = ref([]), version = ref(0);
const busy = ref(false), saving = ref(false), loaded = ref(false), error = ref("");
let sequence = 0;
const ids = computed(() => props.conversation?.knowledgeBaseIds || props.modelValue);
const canRead = computed(() => canGrow("agent:knowledge:read"));
const canSave = computed(() => !props.conversation || canGrow("agent:conversation:update"));
const summary = computed(() => {
  if (!ids.value.length) return "选择知识库";
  const names = ids.value.map(id => bases.value.find(b => b.id === String(id))?.name).filter(Boolean);
  return names.length === ids.value.length && names.length <= 2 ? names.join("、") : `已选 ${ids.value.length} 个知识库`;
});
function toggleBase(id) {
  if (saving.value || !canRead.value || !canSave.value) return;
  selected.value = selected.value.includes(id) ? selected.value.filter(item => item !== id) : [...selected.value, id];
}
async function load() {
  const seq = ++sequence, id = props.conversation?.id;
  busy.value = true; loaded.value = false; error.value = "";
  try {
    const [libraries, detail] = await Promise.all([
      canRead.value ? workspaceApi.get("knowledge/bases") : { items: [] },
      id ? agentApi.conversation(id) : null,
    ]);
    if (seq !== sequence) return;
    bases.value = libraries.items;
    selected.value = [...(detail?.knowledgeBaseIds || props.modelValue)].map(String);
    version.value = detail?.version ?? 0;
    loaded.value = true;
  } catch (e) { if (seq === sequence) error.value = e.message; }
  finally { if (seq === sequence) busy.value = false; }
}
async function show() { open.value = true; await load(); }
async function save() {
  if (saving.value || busy.value || !loaded.value || !canSave.value) return;
  const seq = sequence, id = props.conversation?.id;
  saving.value = true; error.value = "";
  try {
    if (id) {
      const detail = await agentApi.knowledgeBases(id, selected.value, version.value);
      if (seq === sequence && props.conversation?.id === id) emit("saved", detail);
    } else emit("update:modelValue", [...selected.value]);
    if (seq === sequence) open.value = false;
  } catch (e) { if (seq === sequence) error.value = e.message; }
  finally { if (seq === sequence) saving.value = false; }
}
watch(() => props.conversation?.id, () => { sequence++; open.value = false; saving.value = false; loaded.value = false; });
onBeforeUnmount(() => { sequence++; });
</script>
<template>
  <el-popover
    v-model:visible="open"
    trigger="click"
    placement="top-start"
    :width="320"
    :show-arrow="false"
    :offset="10"
    popper-class="knowledge-scope-popper"
    :disabled="loading || (!canRead && !ids.length)"
    @before-enter="load"
  >
    <template #reference>
      <button
        type="button"
        class="knowledge-scope-trigger"
        :class="{ 'is-open': open, 'is-empty': !ids.length }"
        :disabled="loading || (!canRead && !ids.length)"
        aria-label="选择本会话的知识库"
        :title="summary"
      >
        <AppIcon name="book" :size="15" />
        <span class="knowledge-scope-trigger-label">{{ summary }}</span>
        <AppIcon class="knowledge-scope-chevron" name="chevron" :size="12" />
      </button>
    </template>
    <div class="knowledge-scope-panel">
      <div class="knowledge-scope-panel-head">
        <div>
          <strong>知识库</strong>
          <span>本次对话的检索范围</span>
        </div>
        <span v-if="ids.length" class="knowledge-scope-count">已选 {{ ids.length }}</span>
      </div>
      <p class="knowledge-scope-note">只检索选中的知识库；清空后不检索文档，已有消息和引用会保留。</p>
      <el-alert v-if="error" :title="error" type="error" :closable="false" />
      <el-button v-if="error" text size="small" @click="load">重新读取当前选择</el-button>
      <el-skeleton v-if="busy" :rows="3" animated />
      <template v-else>
        <el-alert v-if="!canRead" title="当前没有知识库读取权限，可以清空原有选择。" type="info" :closable="false" />
        <div v-if="bases.length" class="knowledge-scope-list" role="listbox" aria-multiselectable="true" aria-label="知识库">
          <button
            v-for="base in bases"
            :key="base.id"
            type="button"
            class="knowledge-scope-option"
            :class="{ 'is-selected': selected.includes(String(base.id)) }"
            role="option"
            :aria-selected="selected.includes(String(base.id))"
            :disabled="saving || !canRead || !canSave"
            @click="toggleBase(String(base.id))"
          >
            <span class="knowledge-scope-check">
              <AppIcon v-if="selected.includes(String(base.id))" name="check" :size="13" />
            </span>
            <span class="knowledge-scope-option-main">
              <span class="knowledge-scope-option-name">{{ base.name }}</span>
              <span class="knowledge-scope-option-meta">{{ base.documentCount }} 篇文档</span>
            </span>
          </button>
        </div>
        <p v-else-if="canRead" class="knowledge-scope-empty">还没有知识库，可先到“资料与记录 → 知识库”创建并导入文档。</p>
        <p v-if="selected.some(id => !bases.some(base => base.id === id))" class="knowledge-scope-invalid">有知识库已失效或不可访问，请移除后重新选择。</p>
        <p class="knowledge-scope-note">修改会影响后续消息，正在生成的回复继续使用发送时的选择。</p>
      </template>
      <div class="knowledge-scope-panel-footer">
        <button type="button" class="knowledge-scope-clear" :disabled="saving || !canSave || !selected.length" @click="selected = []">清空</button>
        <el-button type="primary" size="small" round :disabled="busy || !loaded || !canSave" :loading="saving" @click="save">完成</el-button>
      </div>
    </div>
  </el-popover>
</template>
<style scoped>
.knowledge-scope-trigger { display:inline-flex; align-items:center; gap:6px; max-width:220px; height:28px; padding:0 9px; border:1px solid var(--aw-border); border-radius:999px; background:var(--aw-surface-muted); color:var(--aw-text-secondary); font:inherit; font-size:12px; line-height:16px; cursor:pointer; transition:color .15s, border-color .15s, background .15s; }
.knowledge-scope-trigger:hover:not(:disabled), .knowledge-scope-trigger.is-open { color:var(--aw-text); border-color:var(--aw-border-strong); background:var(--aw-surface); }
.knowledge-scope-trigger.is-empty { color:var(--aw-text-tertiary); }
.knowledge-scope-trigger:disabled { opacity:.5; cursor:not-allowed; }
.knowledge-scope-trigger > .aw-icon { flex:none; }
.knowledge-scope-trigger-label { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.knowledge-scope-chevron { transform:rotate(90deg); transition:transform .15s; color:var(--aw-text-tertiary); }
.knowledge-scope-trigger.is-open .knowledge-scope-chevron { transform:rotate(-90deg); }
:global(.knowledge-scope-popper.el-popper) { padding:12px; border-radius:14px; border:1px solid var(--aw-border-strong); background:var(--aw-surface); box-shadow:0 8px 30px color-mix(in srgb, var(--aw-text) 12%, transparent); }
.knowledge-scope-panel { display:flex; flex-direction:column; gap:10px; }
.knowledge-scope-panel-head { display:flex; align-items:flex-start; justify-content:space-between; gap:8px; }
.knowledge-scope-panel-head strong { display:block; color:var(--aw-text); font-size:13px; font-weight:600; line-height:18px; }
.knowledge-scope-panel-head span { color:var(--aw-text-tertiary); font-size:11px; line-height:15px; }
.knowledge-scope-count { flex:none; padding:1px 7px; border-radius:999px; background:var(--aw-surface-muted); color:var(--aw-text-secondary) !important; }
.knowledge-scope-note { margin:0; color:var(--aw-text-tertiary); font-size:11px; line-height:16px; }
.knowledge-scope-list { display:flex; flex-direction:column; gap:4px; max-height:220px; overflow-y:auto; }
.knowledge-scope-option { display:flex; align-items:center; gap:10px; width:100%; padding:8px 9px; border:1px solid transparent; border-radius:10px; background:transparent; color:var(--aw-text); font:inherit; text-align:left; cursor:pointer; transition:background .15s, border-color .15s; }
.knowledge-scope-option:hover:not(:disabled) { background:var(--aw-surface-muted); }
.knowledge-scope-option.is-selected { background:color-mix(in srgb, var(--aw-brand) 8%, transparent); border-color:color-mix(in srgb, var(--aw-brand) 25%, transparent); }
.knowledge-scope-option:disabled { opacity:.55; cursor:not-allowed; }
.knowledge-scope-check { display:inline-flex; align-items:center; justify-content:center; flex:none; width:16px; height:16px; border:1px solid var(--aw-border-strong); border-radius:5px; background:var(--aw-surface); color:#fff; }
.knowledge-scope-option.is-selected .knowledge-scope-check { background:var(--aw-brand); border-color:var(--aw-brand); }
.knowledge-scope-option-main { display:flex; flex-direction:column; gap:2px; min-width:0; flex:1; }
.knowledge-scope-option-name { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:13px; line-height:18px; }
.knowledge-scope-option-meta { color:var(--aw-text-tertiary); font-size:11px; line-height:14px; }
.knowledge-scope-empty { margin:0; color:var(--aw-text-secondary); font-size:12px; line-height:17px; }
.knowledge-scope-invalid { margin:0; color:var(--aw-danger); font-size:12px; line-height:16px; }
.knowledge-scope-panel-footer { display:flex; align-items:center; justify-content:space-between; gap:8px; }
.knowledge-scope-clear { padding:2px 4px; border:0; background:transparent; color:var(--aw-text-secondary); font:inherit; font-size:12px; cursor:pointer; }
.knowledge-scope-clear:hover:not(:disabled) { color:var(--aw-text); }
.knowledge-scope-clear:disabled { opacity:.45; cursor:not-allowed; }
</style>