const tones = ["dark", "balanced", "light"] as const;

const images = import.meta.glob<string>("./assets/class-environments/*/*.webp", {
  eager: true, query: "?url", import: "default",
});

export function classEnvironment(className: string, brightness: number | undefined, draw: number) {
  const slug = className.replace(/([a-z])([A-Z])/g, "$1-$2").toLowerCase().replace(/\s+/g, "-");
  const weights = brightness === undefined ? [1, 3, 1] : brightness < .37 ? [0, 2, 5] :
    brightness > .63 ? [5, 2, 0] : [1, 5, 1];
  const ticket = draw * (weights[0] + weights[1] + weights[2]);
  const index = ticket < weights[0] ? 0 : ticket < weights[0] + weights[1] ? 1 : 2;
  const tone = tones[index];
  const url = images[`./assets/class-environments/${slug}/${tone}.webp`];
  if (!url) return undefined;

  return {url, tone, focus: "53% 50%", surface: "#121320", arrangement: "right"};
}
