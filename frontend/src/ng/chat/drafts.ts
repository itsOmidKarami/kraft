/** The words typed in an item's chat and not yet sent, kept per tab so closing the column, or Back on the phone, does
 *  not lose them. One entry per work item; a blank draft keeps nothing. */
const key = (item: string) => `kraft.ng.chat-draft.${item}`;

export function loadDraft(item: string | undefined): string {
  if (!item) return "";
  try { return sessionStorage.getItem(key(item)) ?? ""; } catch { return ""; }
}

export function saveDraft(item: string | undefined, text: string) {
  if (!item) return;
  try {
    if (text) sessionStorage.setItem(key(item), text);
    else sessionStorage.removeItem(key(item));
  } catch { /* nothing kept */ }
}
