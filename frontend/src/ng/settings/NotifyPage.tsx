import { useEffect, useState, type ReactNode } from "react";
import { Monitor, Send, Webhook } from "lucide-react";
import * as api from "../../api";
import { BROWSER_EVENTS, enabledEvents, isEnabled, NOTIFY_EVENTS, notificationText, requestPermission, setEnabled as setBrowserEnabled, setEvents as setBrowserEvents } from "../../browserNotify";
import { ago } from "../../format";
import type { Notify } from "../../types";
import { Inspector } from "../graph/Inspector";
import { useResizable, useWidth } from "../graph/useResizable";
import { HeaderActions } from "../shell/HeaderActions";
import { SavedCue } from "./parts";
import { SAVED } from "./savedWords";
import { ALLOW, browserActive as browserIsActive, BROWSER_OFF, BROWSER_WHY, channelState, CHANNELS, CHECK_AGAIN, CLEAR_URL, CLEAR_URL_TEXT, CLEAR_URL_TITLE, eventMeaning, eventWords, evLine, previewAddress, RETRY, PERMISSION_LEAD, PERMISSION_SHORT, permissionNow, PROGRESS_NOTE, toggled, webhookActive as webhookOn, type Channel, type Permission } from "./notifyWords";
import { Head, Kv, Note } from "../templates/panes/controls";
import { Button } from "../ui/Button";
import { useReason } from "../ui/Reason";
import { WEBHOOK_OFF } from "../ui/reasons";
import { Dialog } from "../ui/Dialog";
import { Switch } from "../ui/Switch";
import { showToast } from "../ui/Toast";
import "../templates/templates.css";
import "./notify.css";
import "./settings.css";
import { usePane } from "../shell/usePane";
import { SAMPLE_INTAKE_TITLE, ALERTS_ON_THIS_DEVICE, TEST_ALERT_SHOWN, ALERTS_IN_BACKGROUND } from "./sharedWords";
import { Badge } from "../ui/Badge";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Whether a webhook URL has an http(s) scheme, the one thing worth refusing before the server does. */
const isHttpUrl = (v: string) => {
  try {
    return /^https?:$/.test(new URL(v).protocol);
  } catch {
    return false;
  }
};

/** Send a test: with the reason beside it while it cannot send. On a card the reason sits above the button.
 *  `quiet` keeps the reason for screen readers (a resting state); `describedBy` points the button at text
 *  already on the page instead of repeating it. */
function TestButton({ card, busy, why, quiet, describedBy, onClick }: { card?: string; busy?: boolean; why: string | null; quiet?: boolean; describedBy?: string; onClick: () => void }) {
  const r = useReason(describedBy ? null : why, { quiet });
  const attrs = describedBy && why ? { "aria-describedby": describedBy } : r.attrs;
  const button = <Button className={card ? "nt-test" : undefined} aria-label={card ? `Send a test, ${card}` : undefined} disabled={busy || !!why} {...attrs} onClick={onClick}><Send size={12} aria-hidden /> Send a test</Button>;
  return card ? <span className="nt-test-box">{r.note}{button}</span> : <>{button}{r.note}</>;
}

type Tab = "overview" | "config" | "yaml";


/** Settings › Notifications (AreaNotifications): the two channels as cards, the
 *  selected one in the side pane. Everything saves on change: switches and event
 *  toggles at once, the webhook URL and link back when their field is left or
 *  Enter is pressed. The webhook is the install's; browser alerts are this browser's. */
export function NotifyPage() {
  const [notify, setNotify] = useState<Notify | null>(null);
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const [sel, setSel] = useState<Channel | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [paneOpen, setPaneOpen] = useState(true);
  usePane(paneOpen);
  const [url, setUrl] = useState("");
  const [urlBad, setUrlBad] = useState<string | null>(null);
  const [base, setBase] = useState<string | null>(null);
  const [browserOn, setBrowserOn] = useState(isEnabled);
  const [browserEvents, setBrowserEventsState] = useState(enabledEvents);
  const [permission, setPermission] = useState<Permission>(permissionNow);
  const [browserTest, setBrowserTest] = useState<{ at: string; error: string | null } | null>(null);
  const [testing, setTesting] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [frame, w] = useWidth();
  const size = useResizable("notify", w);

  const load = () => {
    setErrors({});
    api.getNotify().then(setNotify, (e) => setErrors({ page: message(e) }));
  };
  useEffect(load, []);
  const err = (key: string, text: string | null) => setErrors((e) => ({ ...e, [key]: text }));

  if (!notify)
    return (
      <div className="tpl-note">
        {errors.page && (
          <>
            <p className="set-error" role="alert">{errors.page}</p>
            <Button onClick={load}>{RETRY}</Button>
          </>
        )}
      </div>
    );

  const put = async (key: string, body: Parameters<typeof api.putNotify>[0]): Promise<boolean> => {
    err(key, null);
    try {
      setNotify(await api.putNotify(body));
      return true;
    } catch (e) {
      err(key, message(e));
      return false;
    }
  };
  const link = base ?? notify.base_url ?? "";
  const saved = (key: "url" | "base") => (ok: boolean) => {
    if (!ok) return;
    if (key === "url") setUrl("");
    else setBase(null);
    showToast("Saved · writes notify.yaml");
  };
  const commitUrl = async () => {
    const v = url.trim();
    if (!v) return setUrlBad(null);
    if (!isHttpUrl(v)) return setUrlBad("Start it with http:// or https://");
    setUrlBad(null);
    saved("url")(await put("urlField", { url: v }));
  };
  const commitBase = async () => {
    if (base === null || base.trim() === (notify.base_url ?? "")) return setBase(null);
    const v = base.trim();
    if (v && !isHttpUrl(v)) return err("baseField", "Start it with http:// or https://");
    err("baseField", null);
    saved("base")(await put("baseField", { base_url: v }));
  };
  const onEnter = (commit: () => Promise<void>) => (e: React.KeyboardEvent) => {
    if (e.key === "Enter") void commit();
  };
  const sendTest = async () => {
    setTesting(true);
    err("test", null);
    try {
      const last_test = await api.testNotify();
      setNotify({ ...notify, last_test });
      if (!last_test.error) showToast("Test sent to the webhook");
    } catch (e) {
      err("test", message(e));
    } finally {
      setTesting(false);
    }
  };

  const webhookActive = webhookOn(notify);
  const browserActive = browserIsActive(browserOn, permission);
  const webhookWhy = webhookActive ? null : WEBHOOK_OFF(notify.url_set, !!url.trim());
  const browserWhy = browserActive ? null : !browserOn && permission === "granted" ? BROWSER_OFF : BROWSER_WHY[permission];
  const test = notify.last_test;
  const lastTest = test
    ? test.error
      ? `last attempt ${ago(test.at)}, failed: ${test.error}`
      : `last delivered ${ago(test.at)} · ${test.status} · ${test.ms} ms`
    : "never sent";
  const toggleBrowser = (next: boolean) => {
    setBrowserEnabled(next);
    setBrowserOn(next);
  };
  const toggleBrowserEvent = (id: string) => {
    const next = toggled(browserEvents, id);
    setBrowserEvents(next);
    setBrowserEventsState(next);
  };
  const ask = async () => {
    const next = await requestPermission();
    setPermission(next);
    if (next === "granted") toggleBrowser(true);
  };
  const recheck = () => setPermission(permissionNow());
  const testBrowser = () => {
    try {
      const text = notificationText(NOTIFY_EVENTS[0], "Test alert");
      new Notification(text.title, { body: text.body, icon: "/icon.svg" });
      setBrowserTest({ at: new Date().toISOString(), error: null });
      showToast(TEST_ALERT_SHOWN);
    } catch (e) {
      setBrowserTest({ at: new Date().toISOString(), error: message(e) });
    }
  };
  const browserTestLine = browserTest ? (browserTest.error ? `last attempt ${ago(browserTest.at)}, failed: ${browserTest.error}` : `last shown ${ago(browserTest.at)}`) : "shows an alert on this device now";

  const pick = (c: Channel | null, t: Tab = c ? "config" : "overview") => {
    setSel(c);
    setTab(t);
    setPaneOpen(true);
  };
  const floor = () => {
    setSel(null);
    setTab("overview");
  };
  const openYaml = () => (!sel && tab === "yaml" && paneOpen ? pick(null) : pick(null, "yaml"));
  const yaml = [
    `enabled: ${notify.enabled}`,
    notify.url_set ? "# webhook_url: 0600, never shown" : "# webhook_url: not set",
    `base_url: ${notify.base_url || '""'}`,
    "events:",
    ...notify.events.map((e) => `  - ${e}`),
  ].join("\n");

  const typing = !!url.trim();
  const channels: { id: Channel; icon: ReactNode; name: string; sub: string; active: boolean; events: string[]; extra: string; extraBad?: boolean; testing: boolean; why: string | null; quiet: boolean; test: () => void }[] = [
    {
      id: "webhook", icon: <Webhook size={16} />, name: CHANNELS.webhook, active: webhookActive, events: notify.events,
      sub: notify.url_set ? `URL stored · links to ${link || "no address"}` : "No URL set",
      extra: notify.url_set ? (test ? (test.error ? `last attempt ${ago(test.at)} failed` : `last sent ${ago(test.at)} · ${test.status} OK`) : "never sent") : "nothing can be sent",
      extraBad: !notify.url_set || !!test?.error, testing, why: webhookWhy, quiet: !typing, test: () => void sendTest(),
    },
    {
      id: "browser", icon: <Monitor size={16} />, name: CHANNELS.browser, active: browserActive, events: browserEvents,
      sub: `${ALERTS_IN_BACKGROUND} This device only.`,
      extra: permission === "granted" ? (browserTest ? browserTestLine.replace(/^last /, "") : browserOn ? "" : "alerts switched off") : PERMISSION_SHORT[permission],
      extraBad: permission === "denied" || !!browserTest?.error, testing: false, why: browserWhy, quiet: true, test: testBrowser,
    },
  ];

  const sample = (events: string[]) => {
    const event = NOTIFY_EVENTS.find((e) => events.includes(e.id)) ?? NOTIFY_EVENTS[0];
    const text = notificationText(event, SAMPLE_INTAKE_TITLE);
    return (
      <div className="set-notice" role="img" aria-label={`Preview: ${text.title}. ${text.body}`}>
        <span className="set-notice-icon" aria-hidden>K</span>
        <div className="set-notice-text">
          <span className="set-notice-title">{text.title}</span>
          <span className="set-notice-body">{text.body}</span>
          <span className="set-notice-link">{previewAddress(link)}/work-items/k7m2x9qa</span>
        </div>
      </div>
    );
  };
  const state = (on: boolean) => <span className={on ? "nt-on" : "nt-off"}>{channelState(on)}</span>;

  const overview = sel === "webhook" ? (
    <>
      <Head>Status</Head>
      <Kv k="status" v={state(webhookActive)} />
      <Kv k="last sent" v={notify.url_set ? lastTest.replace(/^last (delivered|attempt) /, "") : "never"} />
      <Head>Notifies</Head>
      <Kv k="events" v={evLine(notify.events)} />
      <Head>A notification looks like</Head>
      {sample(notify.events)}
    </>
  ) : sel === "browser" ? (
    <>
      <Head>Status</Head>
      <Kv k="status" v={state(browserActive)} />
      {permission !== "granted" && <Kv k="permission" v={PERMISSION_SHORT[permission]} />}
      <Head>Notifies</Head>
      <Kv k="events" v={evLine(browserEvents)} />
      <Head>A notification looks like</Head>
      {sample(browserEvents)}
      <Note>Kept in this browser, apart from notify.yaml. {ALERTS_IN_BACKGROUND}</Note>
    </>
  ) : (
    <>
      <Head>Webhook</Head>
      <Kv k="status" v={state(webhookActive)} />
      <Kv k="notifies" v={evLine(notify.events)} muted={!webhookActive} />
      <Head>This browser</Head>
      <Kv k="status" v={state(browserActive)} />
      <Kv k="notifies" v={evLine(browserEvents)} muted={!browserActive} />
      <Head>A notification looks like</Head>
      {sample(notify.events)}
      <Note>Each channel sends only for its own events. Select a channel to change them.</Note>
    </>
  );

  const eventRows = (on: string[], toggle: (id: string) => void, who: string) => (
    <ul className="set-events nt-events">
      {(who === "webhook" ? NOTIFY_EVENTS : BROWSER_EVENTS).map((e) => (
        <li key={e.id} className="set-event">
          <span className="set-event-text"><span>{eventMeaning(e.label)}</span><code className="set-hint is-mono">{e.id}</code></span>
          <Switch label={`${eventMeaning(e.label)} (${who})`} checked={on.includes(e.id)} onChange={() => toggle(e.id)} />
        </li>
      ))}
    </ul>
  );
  const problem = (key: string) => errors[key] && <p className="set-error" role="alert">{errors[key]}</p>;

  const webhookConfig = (
    <>
      <Head>Status</Head>
      <div className="nt-line">
        <span className="set-event-text"><span>{channelState(webhookActive)}</span><span className="set-hint">Kraft POSTs to the webhook when a run stops</span></span>
        <Switch label="Webhook notifications" checked={notify.enabled} onChange={(v) => void put("enabled", { enabled: v })} />
      </div>
      {problem("enabled")}
      <Head>Notifies</Head>
      {eventRows(notify.events, (id) => void put("events", { events: toggled(notify.events, id) }), "webhook")}
      {problem("events")}
      <Note>{PROGRESS_NOTE}</Note>
      <Head>Webhook URL</Head>
      <input className="tpl-pf-input is-mono nt-input" type="password" autoComplete="off" aria-label="Webhook URL" aria-invalid={!!urlBad} aria-describedby={urlBad ? "nt-url-bad" : undefined} placeholder={notify.url_set ? "•••••••• (unchanged)" : "https://ntfy.sh/your-topic"} value={url} onChange={(e) => { setUrl(e.target.value); setUrlBad(null); }} onBlur={() => void commitUrl()} onKeyDown={onEnter(commitUrl)} />
      {urlBad && <p className="set-error" id="nt-url-bad">{urlBad}</p>}
      {problem("urlField")}
      <Note>{notify.url_set ? "A webhook URL is set. It is never shown again, because it usually carries a token. Kept in notify.yaml, 0600. Typing a new one replaces it. Saves when you leave the field." : "Usually carries a token in its path, so Kraft stores it 0600 and never displays it."}</Note>
      <Head>Link back</Head>
      <input className="tpl-pf-input is-mono nt-input" aria-label="Link back" placeholder="http://192.168.1.20:8765" value={link} onChange={(e) => setBase(e.target.value)} onBlur={() => void commitBase()} onKeyDown={onEnter(commitBase)} />
      <Note>What the notification links to. Kraft only knows its bind address, 0.0.0.0 on the LAN, so set the address your phone can reach.</Note>
      {problem("baseField")}
      <Head>Test</Head>
      <div className="nt-line">
        <TestButton busy={testing} why={webhookWhy} quiet={!url.trim()} onClick={() => void sendTest()} />
        {webhookActive && <span className="set-hint">{lastTest}</span>}
      </div>
      {problem("test")}
      {notify.url_set && (
        <>
          <div className="nt-gap"><Button variant="danger" onClick={() => setClearing(true)}>{CLEAR_URL}</Button></div>
          <Note>{CLEAR_URL_TEXT}</Note>
          {problem("url")}
        </>
      )}
    </>
  );
  const lead = PERMISSION_LEAD[permission];
  const browserConfig = (
    <>
      <Head>Permission</Head>
      <div id="nt-perm">
        <p className="nt-lead">{lead.title}</p>
        <p className="set-hint">{lead.text}</p>
        {lead.steps && <ol className="nt-steps">{lead.steps.map((t) => <li key={t}>{t}</li>)}</ol>}
      </div>
      {permission === "default" && <div className="nt-gap"><Button onClick={() => void ask()}>{ALLOW}</Button></div>}
      {permission === "denied" && <div className="nt-gap"><Button onClick={recheck}>{CHECK_AGAIN}</Button></div>}
      {permission !== "unsupported" && (
        <>
          <Head>Alerts</Head>
          <div className="nt-line">
            <span className="set-event-text"><span>{channelState(browserActive)}</span><span className="set-hint">alerts on this device only</span></span>
            <Switch label={ALERTS_ON_THIS_DEVICE} checked={browserOn} disabled={permission !== "granted"} aria-describedby={permission === "granted" ? undefined : "nt-perm"} onChange={toggleBrowser} />
          </div>
          <Head>Notifies</Head>
          {eventRows(browserEvents, toggleBrowserEvent, "this browser")}
          <Note>Independent of the webhook. Kept in this browser, so it saves at once and has no Save button.</Note>
          <Head>Test</Head>
          <div className="nt-line">
            <TestButton why={browserWhy} describedBy={permission === "granted" ? undefined : "nt-perm"} quiet onClick={testBrowser} />
            {!browserWhy && <span className="set-hint">{browserTestLine}</span>}
          </div>
        </>
      )}
    </>
  );

  const body = tab === "yaml" ? (
    <>
      <pre className="nt-yaml" aria-label="notify.yaml">{yaml}</pre>
      <Note>The webhook URL is stored here but never shown, because it usually carries a token. Browser alerts are kept in this browser, not in this file.</Note>
    </>
  ) : tab === "config" ? (sel === "webhook" ? webhookConfig : browserConfig) : overview;
  const tabs = [{ value: "overview", label: "Overview" }, ...(sel ? [{ value: "config", label: "Config" }] : []), ...(sel !== "browser" ? [{ value: "yaml", label: "YAML" }] : [])];
  const title = sel ? CHANNELS[sel] : "notifications";
  const sub = sel === "webhook" ? "notify.yaml" : sel === "browser" ? "this device only" : `notify.yaml · ${SAVED.change}`;

  return (
    <div className="tpl-page" ref={frame}>
      <HeaderActions>
        <SavedCue word={SAVED.change} />
        <Button aria-pressed={!sel && tab === "yaml" && paneOpen} onClick={openYaml}>YAML</Button>
      </HeaderActions>
      <div className="tpl-area">
        <div className="nt-body" style={{ right: size.overlay ? 0 : paneOpen ? size.width : 40 }} onClick={floor}>
          <div className="nt-page">
            <div className="nt-title"><h1>Notifications</h1><p className="lede">Where Kraft tells you it has stopped for you. One webhook (ntfy, Pushover, Slack, Discord, or your own receiver), and alerts in this browser.</p></div>
            <h2 className="nt-h2">Channels</h2>
            {channels.map((c) => (
              <div key={c.id} className={`nt-card${sel === c.id ? " is-sel" : ""}${c.active ? " is-on" : ""}`} onClick={(e) => e.stopPropagation()}>
                <button type="button" className="nt-card-main" aria-pressed={sel === c.id} aria-label={c.name} onClick={() => pick(c.id)}>
                  <span className="nt-icon" aria-hidden>{c.icon}</span>
                  <span className="nt-text">
                    <span className="nt-name">{c.name}</span>
                    <span className="nt-sub">{c.sub}</span>
                    <span className="nt-chips">{c.events.map((id) => <Badge key={id}>{eventWords(id)}</Badge>)}</span>
                  </span>
                  <span className="nt-state">
                    <span className="nt-status"><span className="nt-dot" aria-hidden />{channelState(c.active)}</span>
                    {c.extra && <span className={`nt-extra${c.extraBad ? " is-bad" : ""}`}>{c.extra}</span>}
                  </span>
                </button>
                <TestButton card={c.name} busy={c.testing} why={c.why} quiet={c.quiet} onClick={c.test} />
              </div>
            ))}
          </div>
        </div>
        <Inspector
          id="notify-pane"
          open={paneOpen}
          size={size}
          crumbs={sel ? [{ label: "Notifications", onClick: floor }] : []}
          icon={sel === "webhook" ? "webhook" : sel === "browser" ? "monitor" : "bell"}
          title={title}
          sub={sub}
          tabs={tabs}
          tab={tab}
          onTab={(t) => setTab(t as Tab)}
          onCollapse={() => setPaneOpen(false)}
          onExpand={() => setPaneOpen(true)}
        >
          {body}
        </Inspector>
      </div>
      {clearing && (
        <Dialog
          title={CLEAR_URL_TITLE}
          onClose={() => setClearing(false)}
          footer={<><Button onClick={() => setClearing(false)}>Cancel</Button><Button variant="danger" onClick={() => { setClearing(false); void put("url", { url: "" }); }}>{CLEAR_URL}</Button></>}
        >
          <p>{CLEAR_URL_TEXT}</p>
        </Dialog>
      )}
    </div>
  );
}
