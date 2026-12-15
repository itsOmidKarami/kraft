<!-- One turn of an ACP session (utils/blogAnimation/acp.ts): Kraft's client and its permission gate, the messages, the agent. -->
<script setup lang="ts">
import { acpAt, DENY } from '~/utils/blogAnimation/acp'

const props = defineProps<{ t: number }>()
const s = computed(() => acpAt(props.t))
const CAP = 10
</script>

<template>
  <div class="a-layer">
    <div class="a-side is-kraft">
      <span class="a-pane-title is-big">Kraft</span>
      <span class="a-pane-sub">ACP client</span>
      <div class="a-gate-row">
        <span :class="`a-box ${s.asking ? 'is-run' : s.rows.some(r => r.ask) ? 'is-done' : 'is-todo'}`"><svg
          viewBox="0 0 24 24"
          width="17"
          height="17"
        ><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /></svg></span>
        <span class="a-gate-words">permission gate<em>{{ s.asking ? 'answering…' : 'by the task\'s policy' }}</em></span>
      </div>
      <span class="a-section">Task policy</span>
      <code class="a-policy">deny_tools: [{{ DENY }}]</code>
      <span class="a-section">Item cap</span>
      <div class="a-meter">
        <span :style="{ width: `${Math.max(1.5, (s.cost / CAP) * 100)}%` }" />
      </div>
      <span class="a-meter-words">${{ s.cost.toFixed(2) }} of ${{ CAP.toFixed(2) }}</span>
    </div>

    <div class="a-log">
      <div
        v-for="(r, i) in s.rows"
        :key="i"
        :class="`a-msg is-${r.dir}${r.ask ? ' is-ask' : ''}`"
      >
        <svg
          class="a-arrow"
          viewBox="0 0 24 24"
          width="14"
          height="14"
        ><path :d="r.dir === 'out' ? 'M5 12h14 M13 6l6 6-6 6' : 'M19 12H5 M11 6l-6 6 6 6'" /></svg>
        <span class="a-method">{{ r.method }}</span>
        <span
          v-if="!r.ask"
          class="a-detail"
        >{{ r.detail }}</span>
        <span
          v-else
          class="a-ask"
        >
          <span class="a-detail">{{ r.detail }}</span>
          <span class="a-tool">{{ r.ask.tool }}</span>
          <span :class="`a-verdict is-${r.answer === 'allow_once' ? 'ok' : r.answer === 'reject_once' ? 'bad' : 'wait'}`">{{ r.answer === 'asking' ? '…' : r.answer }}</span>
        </span>
      </div>
    </div>

    <div class="a-side is-agent">
      <span class="a-pane-title is-big">opencode acp</span>
      <span class="a-pane-sub">the agent</span>
      <span :class="`a-box is-${s.agent}`"><svg
        viewBox="0 0 24 24"
        width="17"
        height="17"
      ><polyline points="4 17 10 11 4 5" /><line
        x1="12"
        x2="20"
        y1="19"
        y2="19"
      /></svg></span>
      <span class="a-section">From its entry</span>
      <code class="a-policy">asks_everything</code>
      <code class="a-policy">reports: [tokens, cost]</code>
      <code class="a-policy">shell → Bash</code>
    </div>
  </div>
</template>

<style scoped>
.a-side {
  position: absolute;
  top: 18px;
  width: 196px;
  height: 326px;
  box-sizing: border-box;
  padding: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  border: 1px solid var(--s-border);
  border-radius: 8px;
  background: var(--s-card);
}

.a-side.is-kraft {
  left: 20px;
}

.a-side.is-agent {
  left: 644px;
}

.a-side .a-section {
  margin-top: 8px;
}

.a-gate-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 6px;
}

.a-gate-words {
  display: flex;
  flex-direction: column;
  font: 12px/1.4 var(--a-mono);
  color: var(--s-text);
}

.a-gate-words em {
  font-style: normal;
  color: var(--s-text-muted);
}

.a-policy {
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--s-raised);
  font: 11px var(--a-mono);
  white-space: nowrap;
  color: var(--s-text-sub);
}

.a-meter {
  width: 100%;
  height: 6px;
  border-radius: 3px;
  background: var(--s-hairline);
  overflow: hidden;
}

.a-meter span {
  display: block;
  max-width: 100%;
  height: 100%;
  background: var(--a-run);
}

.a-meter-words {
  font: 12px var(--a-mono);
  color: var(--s-text-sub);
}

/* The messages between them, newest last. */
/* The newest message at the bottom; the oldest scroll off the top. */
.a-log {
  position: absolute;
  left: 232px;
  top: 18px;
  width: 400px;
  height: 326px;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  gap: 5px;
  overflow: hidden;
  mask-image: linear-gradient(to bottom, transparent, #000 28px);
}

.a-msg {
  flex: none;
  height: 28px;
  line-height: 1.4;
  box-sizing: border-box;
  padding: 0 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--s-hairline);
  border-radius: 7px;
  background: var(--s-ground);
  font: 12px var(--a-mono);
  white-space: nowrap;
  animation: a-in 0.35s ease-out;
}

.a-msg.is-ask {
  height: 48px;
  flex-wrap: wrap;
  align-content: center;
  row-gap: 3px;
  border-color: var(--s-border);
  background: var(--s-card);
}

.a-msg.is-ask .a-method {
  font-size: 11px;
  color: var(--s-text-muted);
}

/* An ask's second line: what the agent wants, the tool Kraft names it, and the gate's answer. */
.a-ask {
  width: 100%;
  padding-left: 22px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.a-arrow {
  flex: none;
  color: var(--s-text-muted);
}

.a-msg.is-out .a-arrow {
  color: var(--a-run);
}

.a-method {
  color: var(--s-text);
}

.a-detail {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--s-text-sub);
}

.a-tool {
  margin-left: auto;
  color: var(--s-text-muted);
}

.a-verdict {
  min-width: 78px;
  padding: 0 6px;
  border-radius: 5px;
  line-height: 20px;
  text-align: center;
  border: 1px solid color-mix(in srgb, var(--a-tone) 45%, transparent);
  background: color-mix(in srgb, var(--a-tone) 10%, transparent);
  color: var(--a-tone);
}

.a-verdict.is-ok {
  --a-tone: var(--a-ok);
}

.a-verdict.is-bad {
  --a-tone: var(--a-bad);
}

.a-verdict.is-wait {
  --a-tone: var(--a-run);
}

@keyframes a-in {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
}

@media (prefers-reduced-motion: reduce) {
  .a-msg {
    animation: none;
  }
}
</style>
