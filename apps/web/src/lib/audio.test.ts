import { describe, expect, it } from "vitest";
import {
  base64ToInt16,
  downsample,
  floatToInt16,
  int16ToBase64,
  int16ToFloat,
  rms,
} from "./audio";

describe("audio helpers", () => {
  it("round-trips int16 PCM through base64", () => {
    const pcm = new Int16Array([0, 1, -1, 32767, -32768, 12345]);
    const restored = base64ToInt16(int16ToBase64(pcm));
    expect(Array.from(restored)).toEqual(Array.from(pcm));
  });

  it("converts float <-> int16 within quantization error", () => {
    const floats = new Float32Array([0, 0.5, -0.5, 1, -1]);
    const back = int16ToFloat(floatToInt16(floats));
    back.forEach((v, i) => expect(Math.abs(v - floats[i])).toBeLessThan(1e-3));
  });

  it("clamps out-of-range floats", () => {
    const pcm = floatToInt16(new Float32Array([2, -2]));
    expect(pcm[0]).toBe(32767);
    expect(pcm[1]).toBe(-32768);
  });

  it("downsamples by the rate ratio and passes through when already low", () => {
    const input = new Float32Array(48000).map((_, i) => i);
    const out = downsample(input, 48000, 16000);
    expect(out.length).toBe(16000);
    expect(out[1]).toBe(3); // nearest sample at ratio 3

    const same = new Float32Array([1, 2, 3]);
    expect(downsample(same, 16000, 16000)).toBe(same);
  });

  it("computes RMS, returning 0 for an empty frame", () => {
    expect(rms(new Float32Array([]))).toBe(0);
    expect(rms(new Float32Array([1, -1, 1, -1]))).toBeCloseTo(1);
    expect(rms(new Float32Array([0, 0]))).toBe(0);
  });
});
