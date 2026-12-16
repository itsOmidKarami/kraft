import { createContext, useContext } from "react";

/** True while the page shows a past moment: every control that writes, or that opens a way to write, stays out. */
export const LookingContext = createContext(false);
export const useLooking = () => useContext(LookingContext);
