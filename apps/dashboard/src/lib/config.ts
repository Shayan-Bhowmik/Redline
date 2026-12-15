// The API's base URL, fixed at build time (static export). The local default must use the same
// host as API_PUBLIC_URL (127.0.0.1): the sign-in cookie is set per host, and localhost is another.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
