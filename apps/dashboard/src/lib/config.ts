// The API's base URL, fixed at build time (static export). Local default matches `uvicorn` on 8000.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
