// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// The phone is a separate app shape (W17 brief 0.2): it shares data hooks and
// pure models with the desktop, never a desktop pane. This list is the one door.
// A new shared module needs a line here and a reason.
const ALLOWED = [
  "ui/", // shared primitives, not restyled (R59)
  "theme/",
  "graph/NodeGlyph",
  "graph/types",
  "graph/layout", // the ChainNode type only
  "icons",
  "useMedia", // one live media-query hook, for both layouts
  "useNow", // the half-minute clock ages and countdowns move on, for both layouts
  "settings/docsUrl", // the docs for the running version, one rule for both About pages
  "http",
  "live",
  "shell/aliases", // the shipped addresses that moved, and the #hash fixer (W18 PR 1)
  "chat/", // the agent chat: one component for the laptop's column and the phone's screen, and its item actions
  "item/useItem",
  "item/useEvents",
  "item/useDocuments",
  "item/status",
  "item/actions",
  "item/url",
  "item/paths",
  "item/limitPolicy", // the Raise cap PATCH body that keeps the rest of the override, one for both apps
  "item/chainName",
  "item/oneOff", // the custom parts, the digest an approval names and the added-node check line: a pure model, as the desktop review reads it
  "item/chainValues", // the frozen chain and the caps it resolves to: a node's attempts, wall clock and YAML, read as the desktop reads them
  "item/nodeGraph",
  "item/subagents", // the sub-agent list's words and counts, one definition for both layouts
  "item/useSubagents", // a session's sub-agents and one's prompt, read as the desktop reads them
  "item/scopeView", // isScopeTask and scopesView: a changed-test-scope task's scopes in a round, as the desktop's frame reads them
  "item/graph",
  "item/cause", // failedFix, the forge login words and the work-kept line: a failed card says one thing on both layouts (R15b-01)
  "item/TestsLine", // the gate's last test run, one line, as the desktop's gate pane reads it (R15b-01)
  "item/reviewOutcome", // the agent reviewer's latest outcome at a gate and its words: one lookup for both layouts
  "item/gateRounds", // a gate's rounds, who decided in words, and where it stands: one reader for both layouts
  "item/draft/applied", // appliedRows: what an applied draft set, as the desktop's Config lists it (R14b-04)
  "item/draft/useApplied", // the applied drafts, folded from the whole event log
  "item/draft/view", // lines(): the draft's changes as the desktop's Start dialog lists them (R10b-12)
  "analytics/shared", // the range choices, the gate rows and the disclosure text: one definition for both layouts
  "board/model",
  "board/counts", // the board's counts, one definition for every screen that shows one
  "board/rowText",
  "board/bulk",
  "board/prefs",
  "board/draft/draftBody",
  "board/newWords", // what the new-item composer says, on both layouts
  "review/useReview",
  "review/url",
  "review/finish",
  "review/patch",
  "review/range", // rangeName and threadRange: a thread's lines named as the desktop names them
  "review/RoundSummary", // a gate round in a few lines (how it ended, its review, its thread count): one definition for the desktop's round view and the phone's
  "review/FinishReview", // useSubmit only: the one review submit the desktop sends
  "review/model",
  "templates/draft/useConfigDraft",
  "templates/draft/draftApi",
  "templates/draft/types",
  "templates/draft/view", // counts(), the pure helpers
  "templates/problems", // problemText
  "review/prefs", // DEFAULT_PREFS and the DiffPrefs type: the diff choices Board & code saves
  "settings/savedWords", // what a save-on-change page says about whether it sticks, on both layouts
  "settings/MovedAnchors", // a bookmark to a section that moved off Appearance
  "settings/useTheme", // the theme a page edits and saves on change, and theme.yaml as it reads
  "settings/boardCodeWords", // the code and board choices, on both layouts
  "settings/accessWords", // what Access says, on both layouts
  "settings/updateWords", // what About says about updating when Kraft is free, and the types of its payloads, on both layouts
  "settings/notifyWords", // the channels, their state words and the permission lines, on both layouts
  "settings/storageWords", // the categories and the state note
  "settings/workersWords", // the machines' state, slots and give-up words
  "settings/forgeWords", // the forge accounts' source and state words, on both layouts
  "settings/policy/ctx", // the policy sections' shared context type and problemAt
  "settings/policy/keys", // the set_value keys the Policy page sends
  "settings/policy/sections", // which section a key or a problem belongs to
  "settings/policy/types", // the policy draft's resolve
  "settings/policy/units", // how a number reads and parses
  "settings/intake/checks", // the check sentence and its time
  "settings/intake/cron", // a cron in words
  "settings/intake/pickup", // the pickup rule in one sentence
  "settings/intake/repos", // a repo as the pickers name it
  "settings/intake/types", // the intake draft's resolve and a check row
  "settings/intake/units", // minutes on the page, seconds on the wire
  "harnesses/model", // the harnesses draft's resolve, as types and pure helpers
  "harnesses/ops", // entryOp: the one set_profile patch
  "harnesses/useProviders", // the providers' accepted efforts and models
  "templates/repos/fields", // the Repos rows: label, parse, patch, source
  "templates/repos/types", // reposOf, runningOf, problemsOf
  "templates/repos/evidence", // readiness: the list's can-run-work word, one source with the desktop
  "templates/repos/path", // a repo path with the home directory as ~, one source with the desktop
  "templates/repos/RepoConfig", // setRepo and setEnabled: the preview-checked set_repo
  "templates/fields", // fieldMeta labels and routeOf: a task field goes by one name on both layouts
  "templates/fieldChoices", // the sets a typed or enum field takes, one source with the desktop's Config tab
  "templates/choices", // the steering profiles and harnesses a typed list takes, as data
  "templates/useLibrary", // the published library's components, read once
  "templates/panes/useHarnessOptions", // the harness profiles, read once
  "library/rows", // listRows: the library draft's rows, as data
  "library/types", // the four sections and the ref grammar
  "shell/useDraftCounts", // the draft dots of More
  "apply/store", // the apply state; Restart has one call site, behind the phone's own confirm
  "shell/pageName", // a screen's name: the tab title, the Back label and the not-found links, one source with the desktop
  "shell/usePageChrome", // the tab title and the focus on a new screen's heading, one source with the desktop
  "shell/routes", // the list of pages, as data: Search's Go to rows
  "board/cue", // the stop-kind icon of a Needs you reason, drawn the same on the card and the row
  "offline", // the offline state and its words: one banner text, both layouts
  "item/sharedWords", // wording both layouts show, one source
  "item/cursor", // which node a current id stands on, inside a slice group too: one rule on both layouts
  "item/groupView", // a slice group's groundwork, slices and join, and its words: one model for both layouts
  "board/sharedWords", // wording both layouts show, one source
  "board/repoFiles", // the attach picker's file list and its first-match rule, one source with the desktop
  "settings/sharedWords", // wording both layouts show, one source
  "library/sharedWords", // wording both layouts show, one source
  "shell/sharedWords", // wording both layouts show, one source
  "graph/sharedWords", // wording both layouts show, one source
  "apply/sharedWords", // wording both layouts show, one source
  "review/sharedWords", // wording both layouts show, one source
  "analytics/sharedWords", // wording both layouts show, one source
  "shell/health", // olderServer and useHealth: the restart banner over the board, one test for both layouts
  "shell/KraftDefaultBanner", // useKraftDefault: the drift line over the phone board, one hook for both layouts
  "agents/", // useAgents, actions, words and the approval form: one form for the desktop dialog and the phone sheet
];

const ng = join(dirname(fileURLToPath(import.meta.url)), "..");
const phone = join(ng, "phone") + sep;

const sources = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? sources(join(dir, e.name)) : /\.tsx?$/.test(e.name) && !e.name.includes(".test.") && !e.name.startsWith("testkit") ? [join(dir, e.name)] : [],
  );

/** Every relative import of a file that leaves `ng/phone` for another part of `ng/`. */
export function violations(files: { path: string; text: string }[]): string[] {
  const bad: string[] = [];
  for (const f of files) {
    for (const m of f.text.matchAll(/(?:from|import)\s*\(?\s*["'](\.[^"']*)["']/g)) {
      const target = resolve(dirname(f.path), m[1]);
      if (!target.startsWith(ng + sep) || target.startsWith(phone)) continue;
      const inNg = relative(ng, target).split(sep).join("/").replace(/\.(css|tsx?)$/, "");
      if (!ALLOWED.some((a) => (a.endsWith("/") ? inNg.startsWith(a) : inNg === a))) bad.push(`${relative(ng, f.path)}: ${m[1]}`);
    }
  }
  return bad;
}

describe("ng/phone imports", () => {
  it("take only data hooks, models and shared primitives from the rest of ng/", () => {
    const files = sources(join(ng, "phone")).map((path) => ({ path, text: readFileSync(path, "utf-8") }));
    expect(files.length).toBeGreaterThan(5);
    expect(violations(files)).toEqual([]);
  });

  it("catches a desktop pane, and lets a data hook through", () => {
    const at = join(ng, "phone", "x", "File.tsx");
    const text = (s: string) => [{ path: at, text: s }];
    expect(violations(text('import { StateCard } from "../../item/StateCard";'))).toHaveLength(1);
    expect(violations(text('import { Row } from "../../board/Row";'))).toHaveLength(1);
    expect(violations(text('import { useItem } from "../../item/useItem";\nimport { Button } from "../../ui/Button";'))).toEqual([]);
  });
});

describe("the apply restart call", () => {
  it("is made from two places in ng/phone, More and Access, each behind its own confirm", () => {
    const hits = sources(join(ng, "phone")).filter((f) => /runRestart\(/.test(readFileSync(f, "utf-8")));
    expect(hits.map((f) => relative(ng, f)).sort()).toEqual([join("phone", "areas", "Access.tsx"), join("phone", "more", "More.tsx")]);
    expect(sources(join(ng, "phone")).filter((f) => readFileSync(f, "utf-8").includes("/apply/restart"))).toEqual([]);
  });
});
