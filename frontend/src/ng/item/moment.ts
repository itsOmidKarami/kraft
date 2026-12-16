import { create } from "zustand";
import type { ItemDetail } from "./useItem";

/** The past item the page is looking at, for the parts of the page outside `Workspace` (the header, the cards, the title).
 *  Null `item` is the present. `Workspace` writes it; `ItemPage` reads it, only when `id` is the item on its page. */
export const useMoment = create<{ id: string | null; item: ItemDetail | null; ms: number; set: (id: string, item: ItemDetail, ms: number) => void; clear: () => void }>((set) => ({
  id: null, item: null, ms: 0,
  set: (id, item, ms) => set({ id, item, ms }),
  clear: () => set({ id: null, item: null, ms: 0 }),
}));

/** The past item the time bar is on, only while it is on item `id`: a moment set on another item is not this page's. */
export const usePastItem = (id: string): ItemDetail | null => useMoment((s) => (s.id === id ? s.item : null));
