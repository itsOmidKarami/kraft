import { logUrl } from "../../api";
import type { WorkItem } from "../../types";
import { act } from "../item/actions";
import { takenOverText } from "../item/sharedWords";
import type { ChatActions } from "./Chat";
import { deviceId } from "./device";

/** The chat's actions on one work item: its `escalate` door, Stop or withdraw, dismiss, and the raise-only cap. */
export const itemChatActions = (id: string, reload: () => void): ChatActions => ({
  send: (text, fresh) => act.escalate(id, text, fresh),
  stop: () => act.stopEscalation(id),
  dismiss: (record) => act.dismissMessage(id, record),
  raise: (record, usd) => act.raiseForMessage(id, record, usd),
  answer: (ask, allow) => act.answerAsk(id, ask.id, allow, deviceId(), ask.sha),
  reload,
});

/** Everything the chat needs from an item besides its `chat`. */
export const itemChatProps = (item: Pick<WorkItem, "id" | "takeover">, reload: () => void) => ({
  act: itemChatActions(item.id, reload),
  logUrl: (session: string) => logUrl(item.id, session),
  heldBy: takenOverText(item),
  itemId: item.id,
});
