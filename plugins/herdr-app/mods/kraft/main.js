// The Kraft panel: draws the board, runs `kraft` and tells the person about new
// stops. What to show and when lives in board.js.
//
// Approve, reject and the rest exist only as clicks, never as mod commands: any
// program can send those (`herdr-app do`), and Kraft records a decision as a person's.
import { View, div, svg } from "gpui-kit";
import { h_flex, v_flex, Input, InputState } from "gpui-base";
// The whole module: naming an export this Herdr lacks stops the mod from loading.
import * as herdr from "herdr";
import * as board from "./board.js";

const ANNOUNCED = "kraft.announced";
const WIDTH = "kraft.width";
const ACTION_TIMEOUT = 60_000;
const BUTTONS = {
  read: "Read",
  diff: "Diff",
  approve: "Approve",
  reject: "Reject…",
  answer: "Answer…",
  resume: "Resume",
  retry: "Retry",
  takeover: "Take over",
  session: "Go to session",
  log: "Log",
  web: "Web UI",
};
const FORMS = {
  reject: { hint: "What should change?", send: "Reject" },
  answer: { hint: "Your answer", send: "Send answer" },
};

// Which Kraft the person's shell points at; null until that shell has said.
let settings = null;
const readSettings = async () => {
  try {
    settings ??= board.settings(await herdr.exec("sh", board.SETTINGS, { timeout: board.READ_TIMEOUT }));
  } catch (error) {
    console.error("kraft panel:", error); // the next poll asks again
  }
};
const kraft = (args, timeout = board.READ_TIMEOUT) => {
  const [program, ...rest] = board.kraftArgv(settings ?? [], args);
  return herdr.exec(program, rest, { timeout });
};
const icon = (name) => svg(`mods/kraft/${name}.svg`).size(15).flex_none();
const text = (words, color = herdr.theme().muted) => div().text_size(12).line_height("18px").text_color(color).child(words);
const runningTab = (name) => board.runningTab(herdr.spaces().flatMap((space) => space.tabs), herdr.panes(), name);

export default class Kraft extends View {
  init(_props, cx) {
    this.rows = [];
    this.details = {}; // item id -> its `view show`
    this.open = null; // the open row's item id
    this.form = null; // { verb, detail, input }: a note being written
    this.confirm = null; // the detail whose Approve was clicked once, and when
    this.confirmAt = 0;
    this.busy = false; // an action is running
    this.said = null; // { id, text, failed }: how the last action went
    this.starting = false; // from the click on Start Kraft until the board is read again
    this.started = false; // `kraft admin start` ended
    this.opening = false; // the web UI is on its way
    this.trouble = null; // why starting Kraft or opening its web UI failed
    this.error = null; // why the board couldn't be read
    this.readAt = null; // when it last could
    this.turn = 0; // which settled gate the next poll reads again
    this.badge = undefined; // not set yet: another copy may have left a number
    if (herdr.checking()) return;
    cx.spawn((cx) => this.follow(cx));
    cx.spawn((cx) => this.followClicks(cx));
    if (!herdr.props()?.tab) cx.spawn((cx) => this.followCommands(cx));
  }

  /** The only loop that reads the board. `refresh` cuts its wait short. */
  async follow(cx) {
    for (;;) {
      this.again = false;
      const { started } = this;
      try {
        await this.poll();
      } catch (error) {
        console.error("kraft panel:", error);
      }
      if (started) this.starting = this.started = false;
      cx.notify();
      if (this.again) continue;
      await new Promise((resolve) => {
        this.wake = resolve;
        cx.timer.after(board.interval(Boolean(herdr.window()?.visible)), resolve);
      });
    }
  }

  refresh() {
    this.again = true;
    this.wake?.();
  }

  async poll() {
    await readSettings(); // not part of the time `kraft` takes
    const startedAt = Date.now();
    const outcome = {};
    let rows;
    try {
      outcome.result = await kraft(["view", "list", "--all", "--json"]);
    } catch (error) {
      outcome.error = error;
    }
    try {
      if (outcome.result?.code === 0) rows = board.rows(JSON.parse(outcome.result.stdout));
    } catch {
      // Not a board: `problem` says so.
    }
    if (!rows) {
      this.error = board.problem(outcome, Date.now() - startedAt);
      this.setBadge(0); // the old number would be a guess
      return;
    }
    const details = {};
    for (const { id } of rows) if (this.details[id]) details[id] = this.details[id];
    for (const id of board.needsDetail(herdr.shared(ANNOUNCED), rows, details, this.open, this.turn++)) {
      const detail = await this.show(id);
      if (detail) details[id] = detail;
      else delete details[id];
    }
    rows = board.hold(rows, this.rows, this.open);
    if (this.error) this.trouble = null; // Kraft is back: why it wouldn't start is over
    Object.assign(this, { rows, details, error: null, readAt: startedAt });
    this.setBadge(board.needCount(rows, details));

    // Read and written with no await between, so two copies of the panel can't both tell.
    const before = herdr.shared(ANNOUNCED) ?? null;
    const { memory, news } = board.announce(before, startedAt, rows, details);
    if (memory !== before) herdr.setShared(ANNOUNCED, memory); // redraws every mod
    for (const item of news) this.tell(item);
  }

  /** The item in full, or null when Kraft can't give it now. */
  async show(id) {
    try {
      const result = await kraft(["view", "show", id, "--json"]);
      return result.code === 0 ? JSON.parse(result.stdout) : null;
    } catch {
      return null;
    }
  }

  setBadge(count) {
    const badge = count ? String(count) : null;
    if (badge === this.badge) return;
    this.badge = badge;
    herdr.setBadge(badge);
  }

  tell({ id, title, body }) {
    const ways = {
      herdr: () => herdr.notify({ title, body, level: "warning" }),
      system: () => herdr.systemNotify({ tag: id ?? "kraft", title, body }),
      osascript: () => herdr.exec("osascript", board.osascriptArgs(title, body)),
    };
    const way = board.channel(Boolean(herdr.window()?.active), typeof herdr.systemNotify === "function");
    // Not tried again: the badge and the row still show the stop.
    (async () => ways[way]())().catch((error) => console.error("kraft panel:", error));
  }

  /** A click on a macOS notification opens its row, in a Herdr that has them. */
  async followClicks(cx) {
    if (typeof herdr.nextSystemNotificationClick !== "function") return;
    for (;;) {
      const { tag } = await herdr.nextSystemNotificationClick();
      if (this.open !== tag && this.rows.some((row) => row.id === tag)) this.toggle(tag, cx);
    }
  }

  /** The panel's one command, for a key or the palette. It decides nothing in Kraft. */
  async followCommands(cx) {
    for (;;) {
      const command = await herdr.nextCommand();
      cx.notify(); // ends the loop of a build that was replaced
      if (command === "fold") this.fold();
    }
  }

  /** The panel's block in the layout; none for a copy in a tab. */
  dock() {
    return herdr.props()?.tab ? null : board.dockOf(herdr.layout());
  }

  /** Folds the panel to a strip, or opens it again. It keeps running either way. */
  fold() {
    const dock = this.dock();
    if (!dock) return;
    const px = board.nextWidth(dock, herdr.shared(WIDTH));
    if (!board.narrow(dock.size.px)) herdr.setShared(WIDTH, dock.size.px);
    herdr.run("layout.resize", { id: dock.id, px });
  }

  toggle(id, cx) {
    this.open = this.open === id ? null : id;
    this.confirm = this.trouble = null; // a note being written waits for its row
    if (this.said?.id !== id) this.said = null;
    if (this.open) this.refresh();
    cx.notify();
  }

  click(verb, row, detail, cx) {
    if (this.busy) return;
    if (this.form?.verb === verb && this.form.detail.id === detail.id) return this.form.input.focus();
    this.said = null;
    if (verb === "approve") {
      this.confirm = detail;
      this.confirmAt = Date.now();
      if (this.form?.detail.id === detail.id) this.form = null;
    } else if (FORMS[verb]) {
      const input = InputState.new({ placeholder: FORMS[verb].hint });
      input.on("change", (_e, cx) => cx.notify());
      input.on("submit", (_e, cx) => this.send(cx));
      this.form = { verb, detail, input };
      this.confirm = null;
      input.focus();
    } else if (verb === "resume" || verb === "retry") {
      this.act(verb, detail, undefined, cx);
    } else {
      this.later(() => (verb === "web" ? this.openWeb(board.webPath(detail)) : this.openTab(verb, detail, row)), cx);
    }
    cx.notify();
  }

  /** Sends the note being written. */
  send(cx) {
    if (!this.form) return;
    const { verb, detail, input } = this.form;
    const note = input.value();
    if (board.canSend(note)) this.act(verb, detail, note, cx);
  }

  /** Runs one action at a time and shows Kraft's own sentence about it. Only for the item
   *  as it was `drawn`: Kraft can't tell an answer to one question from the next. */
  act(verb, drawn, note, cx) {
    if (this.busy || !drawn) return; // a click can land just after its button went
    this.busy = true;
    this.said = { id: drawn.id, text: "Sending…" };
    cx.notify();
    cx.spawn(async (cx) => {
      const { id } = drawn;
      const startedAt = Date.now();
      try {
        const fresh = await this.show(id);
        if (!fresh) {
          this.said = { id, text: "Kraft didn't answer. Nothing was sent.", failed: true };
        } else if (!board.sameGate(drawn, fresh) || !board.buttons(fresh).includes(verb)) {
          this.details[id] = fresh;
          if (this.form?.detail.id === id) this.form.detail = fresh; // the text stays, to send after a look
          this.said = { id, text: "This item just changed, so nothing was sent. Look again.", failed: true };
        } else {
          const result = await kraft(board.command(verb, drawn, note), ACTION_TIMEOUT);
          this.said = { id, text: board.reply(result), failed: result.code !== 0 };
          if (result.code === 0 && this.form?.detail.id === id) this.form = null; // a refused note stays, to send again
        }
      } catch (error) {
        const { title } = board.problem({ error }, Date.now() - startedAt);
        this.said = { id, text: `${title}. Check the item before you try again.`, failed: true };
      }
      this.confirm = null;
      this.busy = false;
      this.refresh();
      cx.notify();
    });
  }

  /** Starts `work` on a click, and draws again when it's done. */
  later(work, cx) {
    const done = work();
    cx.notify();
    cx.spawn(async (cx) => {
      await done.catch((error) => console.error("kraft panel:", error));
      cx.notify();
    });
  }

  /** Kraft's web UI in the browser. Kraft is asked for the address each time: it can move. */
  async openWeb(path = "") {
    if (this.opening) return;
    this.opening = true;
    let opened = false;
    try {
      // Its exit code tells of any failed check, so only the answer counts.
      const address = board.webAddress((await this.doctor()).stdout);
      opened = address && (await herdr.exec("open", [address + path])).code === 0;
    } catch (error) {
      console.error("kraft panel:", error);
    }
    this.trouble = opened ? null : "Couldn't open Kraft's web UI.";
    this.opening = false;
  }

  async doctor() {
    await readSettings(); // a click can come before the first poll's answer
    return kraft(["admin", "doctor", "--json"], ACTION_TIMEOUT);
  }

  /** Starts Kraft on this machine; it outlives Herdr. */
  start(cx) {
    if (this.starting) return;
    this.starting = true;
    this.trouble = null;
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        const other = board.elsewhere((await this.doctor()).stdout);
        if (other) {
          this.trouble = `Your agents use the Kraft at ${other}. This panel shows only a Kraft on this Mac.`;
        } else {
          const result = await herdr.exec("sh", board.START, { timeout: ACTION_TIMEOUT });
          if (result.code) this.trouble = board.notStarted(result);
        }
      } catch (error) {
        console.error("kraft panel:", error);
        this.trouble = "Kraft didn't start.";
      }
      this.started = true;
      this.refresh();
      cx.notify();
    });
  }

  async openTab(verb, detail, row) {
    const { name, reuse, args } = board.tab(verb, detail);
    const open = reuse && runningTab(name);
    if (open) return herdr.run("tab.select", { id: open.id });
    if (!args) return;
    await readSettings();
    // `kraft` runs here, so the tab must not land in a space on another machine.
    const here = herdr.spaces().filter((space) => !space.machine);
    const space = here.find((space) => space.active) ?? here[0];
    // Herdr fails a tab whose folder doesn't exist: the repo may be on another machine.
    // The console shows only the repo it starts in, and its one tab serves every item.
    const found = verb !== "console" && await herdr.exec("test", ["-d", row.repo]).then((result) => result.code === 0, () => false);
    herdr.run("tab.new", {
      name,
      folder: found ? row.repo : herdr.home(),
      argv: board.shellArgv(settings ?? [], args),
      ...(space && { space: space.id }),
    });
  }

  render() {
    const t = herdr.theme();
    const count = board.needCount(this.rows, this.details);
    const dock = this.dock();
    // Its own width: a copy elsewhere stays whole while the docked one is folded.
    // Sizes arrive in window pixels, the layout's are before zoom.
    const measure = (size, cx) => {
      const width = size.width / herdr.settings().zoom;
      if (width === this.width) return;
      this.width = width;
      cx.notify();
    };
    if (dock && board.narrow(this.width)) return this.strip(count, t).on_size_change(measure);
    const later = (work) => (_e, cx) => this.later(work, cx);
    const header = h_flex().h(46).pt(11).pl(16).pr(8).gap(2).flex_none().items_center()
      .child(div().flex_1().min_w(0).truncate().text_size(13).font_semibold().child("Kraft"))
      .when(this.error && this.readAt, (el) => el.child(text(`as of ${board.clock(this.readAt)}`).flex_none().mr(4)))
      .when(!this.error && count, (el) => el.child(
        text(`${count} need${count === 1 ? "s" : ""} you`, t.blocked).flex_none().mr(4)))
      .when(!this.error && !(this.width < 240), (el) => el
        .child(this.tool("web", "Open Kraft in the browser", later(() => this.openWeb()), t, this.opening))
        .child(this.tool("console", "Open Kraft's console", later(() => this.openTab("console", {})), t)))
      .when(dock, (el) => el.child(this.tool("fold", "Fold the Kraft panel", () => this.fold(), t)));
    const list = v_flex().id("kraft-rows").flex_1().min_h(0).overflow_y_scrollbar().mode("hover").px(8).pb(8).gap(1)
      .when(this.error && this.rows.length, (el) => el.opacity(0.5))
      .children(this.rows.map((row) => this.row(row, t)))
      .when(!this.rows.length && !this.error, (el) => el.child(div().px(8).child(
        text(this.readAt ? "No live work items. New ones show up here." : "Reading the board…"))));
    const starts = this.error && board.canStart(this.error);
    return v_flex().id("kraft-panel").size_full().on_size_change(measure).bg(t.chrome).text_color(t.foreground)
      .child(header)
      .when(this.error || this.trouble, (el) => el.child(
        v_flex().flex_none().mx(8).mb(8).p(10).gap(4).rounded(8).bg(t.surface)
          .when(this.error, (el) => el.child(div().text_size(12.5).font_medium().child(this.error.title)))
          .when(this.error?.detail, (el) => el.child(text(this.error.detail)))
          .when(this.trouble, (el) => el.child(text(this.trouble, t.blocked)))
          .when(starts, (el) => el.child(h_flex().mt(4).child(this.button("start",
            this.starting ? "Starting Kraft…" : "Start Kraft", (_e, cx) => this.start(cx),
            t, { primary: true, off: this.starting }))))))
      .child(list);
  }

  /** An icon button in the header, sized as Herdr's own. */
  tool(name, label, action, t, off = false) {
    return h_flex().id(`kraft-${name}`).size(26).flex_none().items_center().justify_center().rounded(7)
      .text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground)).cursor_pointer()
      .tooltip(label).accessibility_label(label).on_click(action).child(icon(name)).when(off, (el) => el.opacity(0.5));
  }

  button(id, words, action, t, { primary = false, off = false } = {}) {
    const el = h_flex().id(id).h(26).px(10).flex_none().items_center().rounded(7).text_size(12)
      .bg(primary ? t.solid : t.raised).text_color(primary ? t.solid_foreground : t.foreground).child(words);
    if (off) return el.opacity(0.5);
    return el.cursor_pointer().on_click(action)
      .hover((s) => (primary ? s.opacity(0.85) : s.bg(t.hover))).active((s) => s.opacity(0.7));
  }

  /** The folded panel: how many need you, or "!" when Kraft can't be read. */
  strip(count, t) {
    const label = this.error ? this.error.title : "Open the Kraft panel";
    return v_flex().id("kraft-strip").size_full().items_center().bg(t.chrome).text_color(t.dim)
      .hover((s) => s.bg(t.hover).text_color(t.foreground)).cursor_pointer()
      .tooltip(label).accessibility_label(label).on_click(() => this.fold())
      .child(h_flex().h(46).pt(11).flex_none().items_center().child(icon("fold")))
      .when(this.error || count, (el) => el.child(div().text_size(12).font_semibold()
        .text_color(this.error ? t.muted : t.blocked).child(this.error ? "!" : String(count))));
  }

  row(row, t) {
    const detail = this.details[row.id];
    const open = this.open === row.id;
    const state = board.state(row, detail);
    // One line's height for the dot, the title's first line and the label, so they stay level.
    const line = (el) => el.h(18).flex_none();
    return v_flex().id(`row-${row.id}`).flex_none().rounded(8).when(open, (el) => el.bg(t.surface))
      .child(h_flex().id(`head-${row.id}`).py(6).px(8).gap(8).items_start().rounded(8).cursor_pointer()
        .when(row.parentId, (el) => el.pl(24))
        .hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => this.toggle(row.id, cx))
        .child(line(h_flex()).items_center().child(div().size(8).rounded(4).bg(t[state])))
        .child(div().flex_1().min_w(0).text_size(13).line_height("18px")
          .when(!open, (el) => el.truncate()).child(row.title))
        .child(line(h_flex()).max_w(this.width < 240 ? 90 : 150).items_center().child(div().min_w(0).truncate().text_size(11.5)
          .text_color(state === "blocked" ? t.blocked : t.muted).child(board.label(row, detail)))))
      .when(open, (el) => el.child(this.body(row, detail, t)));
  }

  body(row, detail, t) {
    const body = v_flex().pr(8).pb(10).gap(8).pl(row.parentId ? 40 : 24).child(text(board.which(row)).mt(-4));
    if (!detail) return body.child(text("Reading…"));
    const button = (verb, words, action, look) => this.button(`${verb}-${row.id}`, words, action, t, { off: this.busy, ...look });
    const line = (...buttons) => h_flex().flex_wrap().gap(6).children(buttons);
    const click = (verb) => (_e, cx) => this.click(verb, row, detail, cx);
    const why = board.why(detail);
    const verbs = board.buttons(detail)
      .filter((verb) => verb !== "session" || runningTab(board.tab(verb, detail).name));
    const views = verbs.filter((verb) => board.VIEWS.includes(verb));
    const acts = verbs.filter((verb) => !board.VIEWS.includes(verb));
    const form = this.form?.detail.id === row.id ? this.form : null;
    const confirm = this.confirm?.id === row.id && board.sameGate(this.confirm, detail);
    const said = this.said?.id === row.id ? this.said : null;
    return body
      .when(why, (el) => el.child(text(why)))
      // Looking is quieter than deciding, and comes first.
      .child(h_flex().flex_wrap().ml(-6).my(-3).gap(2).children(views.map((verb) => h_flex().id(`${verb}-${row.id}`)
        .h(24).px(6).items_center().rounded(6).text_size(12).text_color(t.muted).cursor_pointer()
        .hover((s) => s.bg(t.hover).text_color(t.foreground)).active((s) => s.opacity(0.7))
        .on_click(click(verb)).child(BUTTONS[verb]).when(verb === "web" && this.opening, (el) => el.opacity(0.5)))))
      .when(acts.length, (el) => el.child(line(...acts.map((verb) => button(verb, BUTTONS[verb], click(verb))))))
      .when(board.approveElsewhere(detail), (el) => el.child(text("Approve this one in the web UI or the console.")))
      .when(confirm, (el) => el.child(line(
        button("confirm", board.sentence(board.gateName(detail.pending_gate)),
          (_e, cx) => board.deliberate(this.confirmAt, Date.now()) && this.act("approve", this.confirm, undefined, cx),
          { primary: true }),
        button("cancel", "Cancel", (_e, cx) => this.dismiss(cx)))))
      .when(form, (el) => el
        .child(v_flex().on_key_down((e, cx) => {
          if (e.key !== "escape") return;
          cx.stop_propagation();
          this.dismiss(cx);
        }).child(Input.new(form.input).h(32).px(9).rounded(7).border_1().border_color(t.input).bg(t.background)
          .text_size(12.5).text_color(t.foreground)))
        .child(line(
          button("send", FORMS[form.verb].send, (_e, cx) => this.send(cx),
            { primary: true, off: this.busy || !board.canSend(form.input.value()) }),
          button("cancel", "Cancel", (_e, cx) => this.dismiss(cx)))))
      .when(said, (el) => el.child(text(said.text, said.failed ? t.blocked : t.muted)));
  }

  dismiss(cx) {
    if (this.busy) return;
    this.confirm = null;
    if (this.form?.detail.id === this.open) this.form = null; // not another row's note
    cx.notify();
  }
}
