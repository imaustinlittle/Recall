/**
 * Stereo call capture: my microphone on the LEFT channel, the far end of the
 * call (system / tab audio) on the RIGHT channel.
 *
 * Keeping the two sides on separate channels means the server can transcribe
 * each one on its own and label them Me / Them without guessing from voices.
 */

export interface StereoCapture {
  /** Two-channel stream, left = me, right = them. Feed it to a MediaRecorder. */
  stream: MediaStream;
  /** Current loudness of each side, 0 to 1. */
  levels: () => { me: number; them: number };
  /** Stop every track and close the audio graph. */
  close: () => void;
}

export interface StereoCaptureOptions {
  micDeviceId?: string;
}

function rms(analyser: AnalyserNode, buf: Uint8Array<ArrayBuffer>): number {
  analyser.getByteTimeDomainData(buf);
  let sum = 0;
  for (let i = 0; i < buf.length; i++) {
    const v = (buf[i] - 128) / 128;
    sum += v * v;
  }
  // Speech sits well below full scale, so stretch it to fill the meter.
  return Math.min(Math.sqrt(sum / buf.length) * 4, 1);
}

export async function openStereoCapture(
  opts: StereoCaptureOptions = {}
): Promise<StereoCapture> {
  const streams: MediaStream[] = [];
  const ctx = new AudioContext();

  const close = () => {
    streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
    if (ctx.state !== "closed") void ctx.close();
  };

  try {
    // Left: microphone. Echo cancellation helps when the far end plays out of
    // speakers, and is harmless with a headset.
    const mic = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: opts.micDeviceId ? { exact: opts.micDeviceId } : undefined,
        echoCancellation: true,
        noiseSuppression: true,
      },
      video: false,
    });
    streams.push(mic);

    // Right: whatever the computer is playing. Some browsers reject audio-only
    // getDisplayMedia, so ask for video too and drop it straight away.
    const display = await navigator.mediaDevices.getDisplayMedia({
      audio: true,
      video: true,
    });
    display.getVideoTracks().forEach((t) => t.stop());
    streams.push(display);
    if (display.getAudioTracks().length === 0) {
      throw new Error(
        'No system audio was shared. In the browser dialog, choose a tab or your ' +
          'screen and check "Share system audio" before clicking Share.'
      );
    }

    const micSrc = ctx.createMediaStreamSource(mic);
    const farSrc = ctx.createMediaStreamSource(new MediaStream(display.getAudioTracks()));

    // Each merger input is mono, so a stereo source is downmixed automatically.
    const merger = ctx.createChannelMerger(2);
    micSrc.connect(merger, 0, 0);
    farSrc.connect(merger, 0, 1);

    const destination = ctx.createMediaStreamDestination();
    destination.channelCount = 2;
    destination.channelCountMode = "explicit";
    destination.channelInterpretation = "speakers";
    merger.connect(destination);

    const meMeter = ctx.createAnalyser();
    const themMeter = ctx.createAnalyser();
    meMeter.fftSize = themMeter.fftSize = 512;
    micSrc.connect(meMeter);
    farSrc.connect(themMeter);
    const meBuf = new Uint8Array(new ArrayBuffer(meMeter.fftSize));
    const themBuf = new Uint8Array(new ArrayBuffer(themMeter.fftSize));

    return {
      stream: destination.stream,
      levels: () => ({ me: rms(meMeter, meBuf), them: rms(themMeter, themBuf) }),
      close,
    };
  } catch (err) {
    close();
    throw err;
  }
}

/** Audio input devices, with labels once the user has granted mic permission. */
export async function listMicrophones(): Promise<MediaDeviceInfo[]> {
  const all = await navigator.mediaDevices.enumerateDevices();
  return all.filter((d) => d.kind === "audioinput");
}
