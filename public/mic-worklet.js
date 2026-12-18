// Keep the mic off the output bus. One message per ~100 ms, no recording file.
class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = Math.max(1, Math.round(sampleRate / 1280)) * 128;
    this.buffer = new Float32Array(this.size);
    this.cursor = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (let i = 0; i < channel.length; i++) {
      this.buffer[this.cursor++] = channel[i];
      if (this.cursor === this.size) {
        this.port.postMessage(this.buffer, [this.buffer.buffer]);
        this.buffer = new Float32Array(this.size);
        this.cursor = 0;
      }
    }
    return true;
  }
}
registerProcessor('medivoice-mic', MicProcessor);
