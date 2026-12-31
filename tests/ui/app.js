import { createElement } from "react";
import { createRoot } from "react-dom/client";
import plugin from "../../desktop/plugin.js";
plugin.register({
  storage: new Map(),
  register(contribution) {
    if (contribution.area === "composer.top")
      createRoot(document.querySelector("#slot")).render(
        createElement(contribution.render),
      );
  },
});
