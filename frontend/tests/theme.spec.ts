import {expect, test} from "@playwright/test";
import {composition, sampleArtwork, sceneTheme} from "../src/cinematicTheme";

test("artwork colors, framing and composition are deterministic", () => {
  const pixels = new Uint8ClampedArray(12 * 12 * 4);
  for (let y = 0; y < 12; y++) for (let x = 0; x < 12; x++) {
    pixels.set(x < 5 ? [244, 0, 21, 0] : [33, 140, 203, 255], (y * 12 + x) * 4);
  }
  const sample = sampleArtwork(pixels, 12, 12);
  expect(sample?.accent).toEqual([33, 140, 203]);
  expect(sample?.center).toBeGreaterThan(0.6);
  expect(sampleArtwork(new Uint8ClampedArray(4), 1, 1)).toBeUndefined();
  expect(sceneTheme("saber", "human", sample)).toEqual(sceneTheme("saber", "human", sample));
  expect(sceneTheme("saber", "human", sample).accent).not.toBe(sceneTheme("saber", "human").accent);
  expect(["figure", "card", "portrait", undefined].map(composition)).toEqual(["figure", "illustration", "portrait", "archive"]);
});

test("contrast sampling reads a monochrome card's sides without counting transparency", () => {
  const pixels = new Uint8ClampedArray(24 * 24 * 4);
  for (let y = 0; y < 24; y++) for (let x = 0; x < 24; x++) {
    const shade = x >= 7 && x <= 16 ? 242 : 32;
    pixels.set([shade, shade, shade, y < 5 ? 0 : 255], (y * 24 + x) * 4);
  }
  const sample = sampleArtwork(pixels, 24, 24, true);
  expect(sample?.edgeBrightness).toBeCloseTo(32 / 255);
  expect(sample?.brightness).toBeGreaterThan(.4);
});
