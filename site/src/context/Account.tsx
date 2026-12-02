// The signed-in account, from the server's session check (app/(app)/layout.tsx).
import { createContext, useContext } from "react";

export interface Account { email: string; name: string }

export const AccountContext = createContext<Account | null>(null);

export function useAccount(): Account | null {
  return useContext(AccountContext);
}
