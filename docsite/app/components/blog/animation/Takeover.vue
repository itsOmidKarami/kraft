<!-- A takeover of a paused item (utils/blogAnimation/takeover.ts): the board row, the item's chain and your terminal. -->
<script setup lang="ts">
import { edge as solid } from '~/utils/blogAnimation/shared'
import { ID, takeoverAt } from '~/utils/blogAnimation/takeover'

const props = defineProps<{ t: number }>()
const s = computed(() => takeoverAt(props.t))
const PROMPT = { cmd: '$ ', you: '> ', agent: '● ', kraft: '', hint: '' }
</script>

<template>
  <div class="a-layer">
    <div :class="`a-row${s.held ? ' is-held' : ''}`">
      <span class="a-row-id">{{ ID }}</span>
      <span class="a-row-title">Fix the parser on empty input</span>
      <span :class="`a-status is-${s.tone}`">{{ s.status }}</span>
      <span class="a-row-tail">{{ s.tail }}</span>
    </div>

    <svg
      class="a-lines"
      width="340"
      height="400"
    >
      <path
        d="M 170 126 L 170 140"
        class="a-edge"
      />
      <path
        d="M 170 208 L 170 230"
        :class="solid(s.verif !== 'todo')"
      />
      <path
        d="M 170 298 L 170 320"
        :class="solid(s.gate !== 'todo')"
      />
    </svg>
    <span
      class="a-more"
      title="the default chain's other nodes"
    >⋯</span>
    <span
      class="a-start"
      style="left: 160px; top: 106px"
    ><svg
      viewBox="0 0 24 24"
      width="9"
      height="9"
    ><polygon points="6 3 20 12 6 21 6 3" /></svg></span>
    <div
      class="a-node is-side"
      style="left: 148px; top: 142px"
    >
      <span :class="`a-box is-${s.impl}`">
        <svg
          viewBox="0 0 24 24"
          width="17"
          height="17"
        ><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" /><path d="m3.3 7 8.7 5 8.7-5" /><path d="M12 22V12" /></svg>
        <span
          v-if="s.impl === 'paused' && !s.held"
          class="a-paused"
        ><svg
          viewBox="0 0 24 24"
          width="8"
          height="8"
        ><path d="M9 6v12 M15 6v12" /></svg></span>
      </span>
      <span class="a-side-words">
        <span :class="`a-label is-${s.impl}`">implementation</span>
        <span
          v-if="s.held"
          class="a-meta is-amber"
        >taken over</span>
      </span>
    </div>
    <div
      class="a-node is-side"
      style="left: 148px; top: 232px"
    >
      <span :class="`a-box is-${s.verif}`"><svg
        viewBox="0 0 24 24"
        width="17"
        height="17"
      ><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z" /><path d="m3.3 7 8.7 5 8.7-5" /><path d="M12 22V12" /></svg></span>
      <span :class="`a-label is-${s.verif}`">verification</span>
    </div>
    <div
      class="a-node is-side"
      style="left: 148px; top: 322px"
    >
      <span class="a-diamond-box"><span :class="`a-diamond is-${s.gate}`" /></span>
      <span :class="`a-label${s.gate === 'amber' ? ' is-on' : ' is-todo'}`">final_review</span>
    </div>

    <div class="a-term">
      <div class="a-term-bar">
        <span /><span /><span />
        <em>~/repo</em>
      </div>
      <div
        v-for="(l, i) in s.lines"
        :key="i"
        :class="`a-term-line is-${l.kind}`"
      >
        <span class="a-term-prompt">{{ PROMPT[l.kind] }}</span>{{ l.shown }}
      </div>
    </div>
  </div>
</template>

<style scoped>
/* The board row, as board/rowText.ts words it. */
.a-row {
  position: absolute;
  left: 20px;
  top: 22px;
  width: 820px;
  height: 44px;
  box-sizing: border-box;
  padding: 0 14px;
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid var(--s-border);
  border-radius: 8px;
  background: var(--s-card);
  font-size: 13px;
}

.a-row-id {
  font: 12px var(--a-mono);
  color: var(--s-text-muted);
}

.a-row-title {
  font-weight: 500;
  color: var(--s-text);
}

.a-row-tail {
  font: 12px var(--a-mono);
  color: var(--s-text-sub);
}

.a-status {
  margin-left: auto;
  padding: 0 8px;
  border-radius: 5px;
  line-height: 20px;
  white-space: nowrap;
  font-size: 12px;
  border: 1px solid color-mix(in srgb, var(--a-tone) 45%, transparent);
  background: color-mix(in srgb, var(--a-tone) 10%, transparent);
  color: var(--a-tone);
}

.a-status.is-paused {
  --a-tone: var(--s-text-sub);
}

.a-status.is-taken {
  --a-tone: var(--a-warn);
}

.a-status.is-run {
  --a-tone: var(--a-run);
}

.a-status.is-you {
  --a-tone: var(--a-warn);
}

/* The chain, top to bottom, labels to the right of each glyph. */
.a-node.is-side {
  width: auto;
  flex-direction: row;
  gap: 12px;
}

.a-node.is-side .a-box {
  position: relative;
}

.a-side-words {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}

.a-side-words .a-meta {
  margin-top: 0;
}

/* The default chain's nodes between verification and the final review, left out. */
.a-more {
  position: absolute;
  left: 182px;
  top: 300px;
  font: 700 12px/1 var(--a-mono);
  color: var(--s-text-muted);
}

.a-paused {
  position: absolute;
  right: -6px;
  bottom: -6px;
  width: 16px;
  height: 16px;
  box-sizing: border-box;
  border-radius: 50%;
  border: 1px solid var(--s-text-muted);
  background: var(--s-ground);
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--s-text);
}

.a-diamond-box {
  width: 44px;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.a-diamond {
  width: 30px;
  height: 30px;
  box-sizing: border-box;
  border-radius: 4px;
  transform: rotate(45deg);
  border: 1.5px dashed var(--s-stroke);
  background: var(--s-ground);
}

.a-diamond.is-amber {
  border: 1.5px solid var(--a-warn);
  background: var(--s-raised);
}

/* Your terminal: where `kraft item takeover` runs. */
.a-term {
  position: absolute;
  left: 340px;
  top: 92px;
  width: 500px;
  height: 288px;
  box-sizing: border-box;
  padding: 0 14px 12px;
  overflow: hidden;
  border: 1px solid var(--s-border);
  border-radius: 8px;
  background: var(--s-card);
  font: 12px/1.55 var(--a-mono);
  color: var(--s-text);
}

.a-term-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  margin: 0 -14px 8px;
  padding: 0 12px;
  border-bottom: 1px solid var(--s-hairline);
}

.a-term-bar span {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--s-hairline);
}

.a-term-bar em {
  margin-left: 8px;
  font-style: normal;
  color: var(--s-text-muted);
}

.a-term-line {
  margin: 0 0 3px;
  font-size: 12px;
  white-space: pre-wrap;
}

.a-term-prompt {
  color: var(--s-text-muted);
}

.a-term-line.is-kraft {
  color: var(--s-text-sub);
}

.a-term-line.is-you {
  margin: 6px 0;
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--s-raised);
}

.a-term-line.is-agent {
  color: var(--s-text-sub);
}

.a-term-line.is-agent .a-term-prompt {
  color: var(--a-ok);
}

.a-term-line.is-hint {
  font-size: 11.5px;
  color: var(--s-text-sub);
}
</style>
