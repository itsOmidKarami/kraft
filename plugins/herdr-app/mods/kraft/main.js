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
  console: "Console",
};
const FORMS = {
  reject: { hint: "What should change?", send: "Reject" },
  answer: { hint: "Your answer", send: "Send answer" },
};

const kraft = (args, timeout = board.READ_TIMEOUT) => herdr.exec("kraft", args, { timeout });
const foldIcon = () => svg("mods/kraft/fold.svg").size(15);
const runningTab = (name) => board.runningTab(herdr.spaces().flatMap((space) => space.tabs), herdr.panes(), name);

export default class Kraft extends View {
  init(_props, cx) {
    this.rows = [];
    this.details = {}; // item id -> its `view show`
    this.open = null; // the open row's item id
    this.form = null; // { verb, detail, input }: a note being written
    this.confirm = null; // the detail whose Approve was clicked once
    this.busy = false; // an action is running
    this.said = null; // { id, text }: how the last action went
    this.error = null; // why the board couldn't be read
    this.readAt = null; // when it last could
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
      try {
        await this.poll();
      } catch (error) {
        console.error("kraft panel:", error);
      }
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
    for (const id of board.needsDetail(herdr.shared(ANNOUNCED), rows, details, this.open)) {
      const detail = await this.show(id);
      if (detail) details[id] = detail;
      else delete details[id];
    }
    rows = board.hold(rows, this.rows, this.open);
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
    this.form = this.confirm = null;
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
      this.form = null;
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
      cx.spawn(async (cx) => {
        await this.openTab(verb, detail, row);
        cx.notify();
      });
    }
    cx.notify();
  }

  /** Sends the note being written. */
  send(cx) {
    if (!this.form) return;
    const { verb, detail, input } = this.form;
    const text = input.value();
    if (board.canSend(text)) this.act(verb, detail, text, cx);
  }

  /** Runs one action at a time and shows Kraft's own sentence about it. Only for the item
   *  as it was `drawn`: Kraft can't tell an answer to one question from the next. */
  act(verb, drawn, text, cx) {
    if (this.busy || !drawn) return; // a click can land just after its button went
    this.busy = true;
    cx.notify();
    cx.spawn(async (cx) => {
      const { id } = drawn;
      const startedAt = Date.now();
      try {
        const fresh = await this.show(id);
        if (!fresh) {
          this.said = { id, text: "Kraft didn't answer. Nothing was sent." };
        } else if (!board.sameGate(drawn, fresh) || !board.buttons(fresh).includes(verb)) {
          this.details[id] = fresh;
          if (this.form) this.form.detail = fresh; // the text stays, to send after a look
          this.said = { id, text: "This item just changed, so nothing was sent. Look again." };
        } else {
          const result = await kraft(board.command(verb, drawn, text), ACTION_TIMEOUT);
          this.said = { id, text: board.reply(result) };
          if (result.code === 0) this.form = null; // a refused note stays, to send again
        }
      } catch (error) {
        const { title } = board.problem({ error }, Date.now() - startedAt);
        this.said = { id, text: `${title}. Check the item before you try again.` };
      }
      this.confirm = null;
      this.busy = false;
      this.refresh();
      cx.notify();
    });
  }

  async openTab(verb, detail, row) {
    const { name, reuse, args } = board.tab(verb, detail);
    const open = reuse && runningTab(name);
    if (open) return herdr.run("tab.select", { id: open.id });
    if (!args) return;
    // `kraft` runs here, so the tab must not land in a space on another machine.
    const here = herdr.spaces().filter((space) => !space.machine);
    const space = here.find((space) => space.active) ?? here[0];
    // Herdr fails a tab whose folder doesn't exist: the repo may be on another machine.
    // The console shows only the repo it starts in, and its one tab serves every item.
    const found = verb !== "console" && await herdr.exec("test", ["-d", row.repo]).then((result) => result.code === 0, () => false);
    herdr.run("tab.new", {
      name,
      folder: found ? row.repo : herdr.home(),
      argv: board.shellArgv(args),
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
    const quiet = (text) => div().text_size(12).text_color(t.dim).child(text);
    const header = h_flex().flex_none().items_center().px(14).pt(12).pb(8)
      .child(div().flex_1().text_size(13).font_semibold().child("Kraft"))
      .when(this.error && this.readAt, (el) => el.child(quiet(`as of ${board.clock(this.readAt)}`)))
      .when(!this.error && count, (el) => el.child(
        div().text_size(12).text_color(t.blocked).child(`${count} need${count === 1 ? "s" : ""} you`)))
      .when(dock, (el) => el.child(h_flex().id("kraft-fold").size(22).ml(6).flex_none().items_center().justify_center()
        .rounded(6).text_color(t.dim).hover((s) => s.bg(t.hover).text_color(t.foreground)).cursor_pointer()
        .tooltip("Fold the Kraft panel").on_click(() => this.fold()).child(foldIcon())));
    const list = v_flex().id("kraft-rows").flex_1().min_h(0).overflow_y_scrollbar().px(6).pb(10).gap(1)
      .when(this.error && this.rows.length, (el) => el.opacity(0.5))
      .children(this.rows.map((row) => this.row(row, t)))
      .when(!this.rows.length && !this.error, (el) => el.child(
        div().px(8).child(quiet(this.readAt ? "No live work items." : "Reading the board…"))));
    return v_flex().id("kraft-panel").size_full().on_size_change(measure).bg(t.chrome).text_color(t.foreground)
      .child(header)
      .when(this.error, (el) => el.child(
        v_flex().flex_none().mx(10).mb(8).p(10).gap(3).rounded(8).bg(t.surface)
          .child(div().text_size(12.5).font_medium().child(this.error.title))
          .when(this.error.detail, (el) => el.child(quiet(this.error.detail)))))
      .child(list);
  }

  /** The folded panel: how many need you, or "!" when Kraft can't be read. */
  strip(count, t) {
    return v_flex().id("kraft-strip").size_full().items_center().pt(12).gap(10).bg(t.chrome).text_color(t.dim)
      .hover((s) => s.bg(t.hover)).cursor_pointer()
      .tooltip(this.error ? this.error.title : "Open the Kraft panel").on_click(() => this.fold())
      .child(foldIcon())
      .when(this.error || count, (el) => el.child(div().text_size(12).font_semibold()
        .text_color(this.error ? t.dim : t.blocked).child(this.error ? "!" : String(count))));
  }

  row(row, t) {
    const detail = this.details[row.id];
    const open = this.open === row.id;
    const state = board.state(row, detail);
    return v_flex().id(`row-${row.id}`).flex_none().rounded(8).when(open, (el) => el.bg(t.surface))
      .child(h_flex().id(`head-${row.id}`).h(32).px(8).gap(8).items_center().rounded(8).cursor_pointer()
        .when(row.parentId, (el) => el.pl(24))
        .hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => this.toggle(row.id, cx))
        .child(div().size(8).rounded(4).flex_none().bg(t[state]))
        .child(div().flex_1().min_w(0).truncate().text_size(13).child(row.title))
        .child(div().flex_none().max_w(150).truncate().text_size(11.5)
          .text_color(state === "blocked" ? t.blocked : t.dim).child(board.label(row, detail))))
      .when(open, (el) => el.child(this.body(row, detail, t)));
  }

  body(row, detail, t) {
    const text = (words, color) => div().text_size(12).text_color(color).child(words);
    const body = v_flex().px(8).pb(10).gap(8).pl(row.parentId ? 40 : 24);
    if (!detail) return body.child(text("Reading…", t.dim));
    const button = (id, words, action, primary = false) => h_flex().id(`${id}-${row.id}`).h(26).px(10)
      .items_center().rounded(7).text_size(12).cursor_pointer()
      .bg(primary ? t.solid : t.raised).text_color(primary ? t.solid_foreground : t.foreground)
      .when(this.busy, (el) => el.opacity(0.5))
      .hover((s) => s.opacity(0.85)).on_click(action).child(words);
    const line = (...buttons) => h_flex().flex_wrap().gap(6).children(buttons);
    const why = board.why(detail);
    const verbs = board.buttons(detail)
      .filter((verb) => verb !== "session" || runningTab(board.tab(verb, detail).name));
    const form = this.form?.detail.id === row.id ? this.form : null;
    const confirm = this.confirm?.id === row.id && board.sameGate(this.confirm, detail);
    return body
      .when(why, (el) => el.child(text(why, t.muted)))
      .child(line(...verbs.map((verb) => button(verb, BUTTONS[verb], (_e, cx) => this.click(verb, row, detail, cx)))))
      .when(board.approveInConsole(detail), (el) => el.child(text("Approve this one in the console.", t.dim)))
      .when(confirm, (el) => el.child(line(
        button("confirm", `Approve ${detail.pending_gate}`, (_e, cx) => this.act("approve", this.confirm, undefined, cx), true),
        button("cancel", "Cancel", (_e, cx) => this.dismiss(cx)))))
      .when(form, (el) => el
        .child(Input.new(form.input).h(32).px(9).rounded(8).border_1().border_color(t.input).bg(t.background)
          .text_size(12.5).text_color(t.foreground))
        .child(line(
          button("send", FORMS[form.verb].send, (_e, cx) => this.send(cx), true)
            .when(!board.canSend(form.input.value()), (el) => el.opacity(0.5)),
          button("cancel", "Cancel", (_e, cx) => this.dismiss(cx)))))
      .when(this.said?.id === row.id, (el) => el.child(text(this.said.text, t.accent)));
  }

  dismiss(cx) {
    if (this.busy) return;
    this.form = this.confirm = null;
    cx.notify();
  }
}
