RSpec.describe VoiceListener do
  subject(:listener) do
    described_class.new(worker: worker, assistant: assistant, mirror: mirror, lock: lock)
  end

  let(:worker) { instance_double(VoiceWorker) }
  let(:assistant) { instance_double(Assistant) }
  let(:mirror) { instance_double(VoiceMirror, ready: nil, user: nil, assistant: nil, error: nil) }
  let(:lock) { TurnLock.new }

  describe "#handle_event" do
    context "with a ready event (TTS available)" do
      let(:evt) do
        {
          "event" => "ready",
          "wake" => "openwakeword:hey_jarvis",
          "stt" => "faster-whisper:medium",
          "tts" => "piper:pt_BR-faber-medium"
        }
      end

      before { listener.handle_event(evt) }

      it { expect(mirror).to have_received(:ready).with(evt) }
    end

    context "with a transcript event carrying text" do
      before do
        allow(assistant).to receive(:chat) do |_text, &block|
          ["são ", "14h ", "30"].each { |d| block.call(d) }
        end
        allow(worker).to receive(:speak)
        listener.handle_event("event" => "ready", "tts" => "piper")
        listener.handle_event("event" => "transcript", "text" => "que horas são")
      end

      it { expect(mirror).to have_received(:user).with("que horas são") }
      it { expect(assistant).to have_received(:chat).with("que horas são") }
      it { expect(mirror).to have_received(:assistant).with("são 14h 30") }
      it { expect(worker).to have_received(:speak).with("são 14h 30") }
    end

    context "with an empty transcript (filtered upstream)" do
      before { listener.handle_event("event" => "transcript", "text" => "") }

      it { expect(mirror).not_to have_received(:user) }
    end

    context "when TTS is unavailable" do
      before do
        allow(assistant).to receive(:chat).and_yield("olá")
        allow(worker).to receive(:speak)
        listener.handle_event("event" => "ready", "tts" => "unavailable")
        listener.handle_event("event" => "transcript", "text" => "oi")
      end

      it { expect(worker).not_to have_received(:speak) }
    end

    context "with an error event" do
      before { listener.handle_event("event" => "error", "phase" => "stt", "message" => "boom") }

      it { expect(mirror).to have_received(:error).with("stt: boom") }
    end

    context "with a speaking_start event" do
      before { listener.handle_event("event" => "speaking_start") }

      it { expect(listener.state).to eq(:speaking) }

      context "when followed by a speaking_end event" do
        before { listener.handle_event("event" => "speaking_end", "aborted" => false) }

        it { expect(listener.state).to eq(:idle) }
      end
    end
  end
end
