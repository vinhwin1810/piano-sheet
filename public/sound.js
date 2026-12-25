// Takes the sound out of a file before it is sent. A minute of video from a phone is 60 MB or more, its sound is only 1 MB.
// The sound is copied as it is, so nothing is lost, and what else is in the file, such as where it was filmed, stays on the phone.
const MOST = 50 * 1024 * 1024; // the largest file that free Supabase storage takes
const SMALL = 3 * 1024 * 1024; // not worth the trouble

export async function soundOf(file, progress, signal) {
  if (file.size <= SMALL || (file.type.startsWith("audio/") && file.size <= MOST)) return file;
  for (const how of [{}, { codec: "opus", bitrate: 160_000 }]) { // copied, and when that is still too large, compressed
    try {
      const sound = await extract(file, how, progress, signal);
      if (sound.size <= MOST) return sound;
    } catch (e) {
      if (signal.aborted) throw e;
      console.warn(e);
      break;
    }
  }
  if (file.size <= MOST) return file;
  throw new RangeError("too large");
}

async function extract(file, audio, progress, signal) {
  const { ALL_FORMATS, BlobSource, BufferTarget, Conversion, Input, MkvOutputFormat, Output } = await import("./vendor/mediabunny/mediabunny.min.js");
  const target = new BufferTarget();
  const work = await Conversion.init({
    input: new Input({ source: new BlobSource(file), formats: ALL_FORMATS }),
    output: new Output({ format: new MkvOutputFormat(), target }),
    tracks: "primary", video: { discard: true }, audio, tags: {}, showWarnings: false,
  });
  if (!work.isValid) throw new Error("There is no sound in this file that the browser can read");
  work.onProgress = progress;
  signal.addEventListener("abort", () => work.cancel());
  signal.throwIfAborted();
  await work.execute();
  return new Blob([target.buffer], { type: "audio/x-matroska" });
}

// fetch cannot tell how much has been sent, so this is the older way.
export function send(url, blob, progress, signal) {
  return new Promise((done, fail) => {
    if (signal.aborted) return fail(signal.reason);
    const call = new XMLHttpRequest();
    call.open("PUT", url);
    call.setRequestHeader("Content-Type", blob.type || "application/octet-stream");
    call.upload.onprogress = (e) => { if (e.total) progress(e.loaded / e.total); };
    call.onload = () => { if (call.status < 300) return done(); console.warn(call.status, call.responseText); fail(new Error()); };
    call.onerror = () => fail(new TypeError("no connection"));
    call.onabort = () => fail(signal.reason);
    signal.addEventListener("abort", () => call.abort());
    call.send(blob);
  });
}
