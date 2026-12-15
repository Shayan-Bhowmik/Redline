"use client";
import { useSyncExternalStore } from "react";

import { isWaking, subscribeWaking } from "@/lib/api/waking";
import { getSession, subscribeSession } from "@/lib/session";

// The static HTML is rendered at build time with no session and nothing waking.
export const useSession = () => useSyncExternalStore(subscribeSession, getSession, () => null);
export const useWaking = () => useSyncExternalStore(subscribeWaking, isWaking, () => false);
