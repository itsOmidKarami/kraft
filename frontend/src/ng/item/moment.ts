import { create } from "zustand";
import type { ItemDetail } from "./useItem";

/** The past item the page is looking at, for the parts of the page outside `Workspace` (the header, the cards, the title).
 *  Null `item` is the present. `Workspace` writes it; `ItemPage` reads it, only when `id` is the item on its page. */
export const useMoment = create<{ id: string | null; item: ItemDetail | null; ms: number; set: (id: string, item: ItemDetail, ms: number) => void; clear: () => void }>((set) => ({
  id: null, item: null, ms: 0,
  set: (id, item, ms) => set({ id, item, ms }),
  clear: () => set({ id: null, item: null, ms: 0 }),
}));
