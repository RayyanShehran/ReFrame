import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import RootLayout from "./layout";

vi.mock("next/font/local", () => ({ default: () => ({ variable: "inter-tight-variable" }) }));

it("sets the font variable on the root element, where --font-sans reads it", () => {
  expect(renderToStaticMarkup(<RootLayout><p>Page</p></RootLayout>)).toMatch(/<html[^>]*class="inter-tight-variable"/);
});
