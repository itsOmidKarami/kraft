import { shortId } from "../../../format";
import { Chat } from "../../chat/Chat";
import { itemChatProps } from "../../chat/forItem";
import type { ItemDetail } from "../../item/useItem";
import { ScreenHeader } from "../nav/ScreenHeader";

/** `/work-items/:id?chat=1`: the chat with the escalation agent, full screen, its reply box pinned at the bottom. */
export function ChatScreen({ item, reload }: { item: ItemDetail & { chat: NonNullable<ItemDetail["chat"]> }; reload: () => void }) {
  return (
    <>
      <ScreenHeader id={item.bead_id || shortId(item.id)} />
      <div className="ph-chat">
        <Chat chat={item.chat} {...itemChatProps(item, reload)} pinned />
      </div>
    </>
  );
}
