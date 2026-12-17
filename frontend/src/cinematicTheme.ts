export type Composition = "figure" | "illustration" | "portrait" | "archive";
type RGB = [number, number, number];

export type ArtworkSample = {
  accent: RGB;
  secondary: RGB;
  wide: boolean;
  center: number;
  brightness: number;
  edgeBrightness?: number;
};

export function composition(kind?: string): Composition {
  if (kind === "figure") return "figure";
  if (kind === "card") return "illustration";
  if (kind === "portrait") return "portrait";
  return "archive";
}

export function sampleArtwork(pixels: Uint8ClampedArray, width: number, height: number, includeNeutral = false): ArtworkSample | undefined {
  const bins = new Map<number, {color: RGB; weight: number}>();
  let total = 0;
  let light = 0;
  let center = 0;
  let sampleSize = 0;
  let edgeLight = 0;
  let edgeSize = 0;
  for (let index = 0; index < pixels.length; index += 4) {
    const [red, green, blue, alpha] = [pixels[index], pixels[index + 1], pixels[index + 2], pixels[index + 3]];
    if (alpha < 180) continue;
    const x = (index / 4) % width;
    const y = Math.floor(index / 4 / width);
    const luma = (red * 0.213 + green * 0.715 + blue * 0.072) / 255;
    const saturation = (Math.max(red, green, blue) - Math.min(red, green, blue)) / 255;
    total++;
    light += luma;
    center += x;
    if (includeNeutral && y >= height * .15 && y < height * .82 &&
        ((x >= width * .08 && x < width * .28) || (x >= width * .72 && x < width * .92))) {
      edgeLight += luma;
      edgeSize++;
    }
    if (luma < 0.14 || luma > 0.88 || saturation < 0.13 || y > height * 0.93 || x < width * 0.05 || x > width * 0.95) continue;
    const key = (red >> 5) * 64 + (green >> 5) * 8 + (blue >> 5);
    const weight = 1 + saturation * 2;
    const bin = bins.get(key) ?? {color: [0, 0, 0], weight: 0};
    bin.color[0] += red * weight;
    bin.color[1] += green * weight;
    bin.color[2] += blue * weight;
    bin.weight += weight;
    bins.set(key, bin);
    sampleSize++;
  }
  if (!total || (!includeNeutral && sampleSize < 4)) return undefined;
  const ranked = [...bins.values()].sort((a, b) => b.weight - a.weight);
  const color = (slot: typeof ranked[number]) => slot.color.map(channel => Math.round(channel / slot.weight)) as RGB;
  const neutral = Math.round(light / total * 255);
  const accent: RGB = sampleSize >= 4 ? color(ranked[0]) : [neutral, neutral, neutral];
  const alternate = ranked.find(slot => color(slot).reduce((sum, channel, index) => sum + Math.abs(channel - accent[index]), 0) > 100);
  return {accent, secondary: alternate ? color(alternate) : accent, brightness: light / total,
    edgeBrightness: edgeSize >= 4 ? edgeLight / edgeSize : undefined,
    center: width > 1 ? center / total / (width - 1) : 0.5, wide: width / height > 1.12};
}

const attributeColors: Record<string, RGB> = {
  human: [93, 159, 192], earth: [122, 163, 138], sky: [102, 134, 204],
  star: [159, 137, 202], beast: [179, 101, 115],
};
const classColors: Record<string, RGB> = {
  saber: [81, 154, 193], shielder: [139, 117, 188], rider: [91, 155, 152],
  caster: [130, 111, 191], berserker: [173, 95, 108], archer: [164, 132, 88],
};

export function sceneTheme(className?: string, attribute?: string, sample?: ArtworkSample) {
  const hint = attributeColors[attribute?.toLowerCase() ?? ""] ?? classColors[className?.toLowerCase() ?? ""] ?? [83, 133, 171];
  const base = sample?.accent ?? hint;
  const light = base.map((channel, index) => Math.round(channel * 0.83 + hint[index] * 0.17));
  const accent = light.map(channel => Math.round(channel * 0.47 + 135));
  const secondary = sample?.secondary ?? hint;
  return {accent: `rgb(${accent.join(" ")})`, glow: `rgb(${light.join(" ")})`,
    surface: `rgb(${secondary.map(channel => Math.round(channel * 0.085 + 5)).join(" ")})`,
    wide: sample?.wide ?? false, anchor: `${Math.round(44 + (sample?.center ?? 0.5) * 12)}%`,
    haze: sample && sample.brightness > 0.55 ? 0.37 : 0.25};
}

export function sampleImage(image: HTMLImageElement, includeNeutral = false) {
  const scale = 48 / Math.max(image.naturalWidth, image.naturalHeight);
  if (!Number.isFinite(scale)) return undefined;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
  const context = canvas.getContext("2d", {willReadFrequently: true});
  if (!context) return undefined;
  try {
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return sampleArtwork(context.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height, includeNeutral);
  } catch {
    return undefined;
  }
}
