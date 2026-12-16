// This worker has no session credentials, microphone access or Live socket.
// Only the four fixed model files and the runtime are loaded from this site.
import { t as initRuntime, n as createDetector } from "./vendor/jindou-kws-v1.js";

const model = {
  encoder: "jindou-v1-encoder.onnx", decoder: "jindou-v1-decoder.onnx",
  joiner: "jindou-v1-joiner.onnx", tokens: "jindou-v1-tokens.txt",
};
const keywords = [{
  label: "你好金豆", score: 1, threshold: 0.25,
  matches: [{ tokens: "n ǐ h ǎo j īn d òu".split(" ") }],
}];

async function loadAsset(name) {
  const response = await fetch(new URL("./vendor/" + name, import.meta.url), {
    credentials: "omit", mode: "same-origin", redirect: "error", cache: "force-cache",
  });
  if (!response.ok) throw new Error("Model unavailable");
  return [name, new Uint8Array(await response.arrayBuffer())];
}

async function boot() {
  const [runtime, assets] = await Promise.all([
    initRuntime(), Promise.all(Object.values(model).map(loadAsset)),
  ]);
  for (const [file, bytes] of assets) runtime.FS.writeFile("/" + file, bytes);
  const paths = Object.fromEntries(Object.entries(model).map(([k, file]) => [k, "/" + file]));
  const detector = createDetector(runtime, { model: paths, keywords, maxActivePaths: 8 });
  let epoch = 0;
  self.onmessage = ({ data }) => {
    if (data.type === "listen") {
      detector.reset();
      epoch = data.epoch;
    } else if (epoch && data.epoch === epoch && data.type === "pcm") {
      const hit = detector.processAudio(data.samples, data.rate).length > 0;
      self.postMessage({ type: hit ? "wake" : "ack", epoch });
      if (hit) {
        epoch = 0;
        detector.reset();
      }
    } else if (data.type === "pause") {
      epoch = 0;
      detector.reset();
    }
  };
  self.postMessage({ type: "ready" });
}
boot().catch(() => self.postMessage({ type: "failed" }));
