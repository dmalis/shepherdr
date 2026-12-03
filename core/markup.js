// Mark up's words and its pin in words: tap a page an agent made to drop a pin, write what should change, and Send
// gives it to the agent that keeps it (shepherdr-artifact note --spot "x,y"). The pin is fractions of the page's width and
// height (0 to 1), so it means the same at any size; shepherdr-artifact says it to the agent in the same words (spot_of).

const REGION_Y = ["top", "middle", "bottom"], REGION_X = ["left", "center", "right"];
const clamp = (v) => Math.min(1, Math.max(0, Number(v) || 0));

/** The pin in words: "42% from the left, 31% from the top of the page (near the top center)". */
export function describe(s) {
  const x = clamp(s?.x), y = clamp(s?.y);
  const third = (v) => Math.min(2, Math.floor(v * 3));
  const yx = [REGION_Y[third(y)], REGION_X[third(x)]];
  const near = yx[0] === "middle" && yx[1] === "center" ? "the middle" : yx[0] === "middle" ? `the middle ${yx[1]}` : yx[1] === "center" ? `the ${yx[0]} center` : `the ${yx[0]} ${yx[1]}`;
  return `${Math.round(x * 100)}% from the left, ${Math.round(y * 100)}% from the top of the page (near ${near})`;
}
