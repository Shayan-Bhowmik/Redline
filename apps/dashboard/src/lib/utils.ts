import { createCn } from "cn/config";

// Teach the class merger about Redline's custom tokens (globals.css), so `text-body` is merged as a
// font size (not a color) and `rounded-pill` replaces `rounded-full` instead of both being kept.
export const cn = createCn({
  extend: {
    classGroups: {
      "font-size": [{ text: ["hero", "section", "page", "card-title", "body", "button", "code"] }],
      rounded: [{ rounded: ["btn", "tile", "pill", "card"] }],
      shadow: [{ shadow: ["card"] }],
    },
  },
});
