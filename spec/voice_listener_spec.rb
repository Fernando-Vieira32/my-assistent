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
      it "mirrors the readiness notice" do
        evt = {
          "event" => "ready",
          "wake" => "openwakeword:hey_jarvis",
          "stt" => "faster-whisper:medium",
          "tts" => "piper:pt_BR-faber-medium"
        }
        listener.handle_event(evt)
        expect(mirror).to have_received(:ready).with(evt)
      end
    end

    context "with a transcript event carrying text" do
      before do
        allow(assistant).to receive(:chat) do |_text, &block|
          ["são ", "14h ", "30"].each { |d| block.call(d) }
        end
        allow(worker).to receive(:speak)
        listener.handle_event("event" => "ready", "tts" => "piper")
      end

      it "mirrors transcript, drives chat, mirrors reply, and speaks it" do
        listener.handle_event("event" => "transcript", "text" => "que horas são")

        expect(mirror).to have_received(:user).with("que horas são")
        expect(assistant).to have_received(:chat).with("que horas são")
        expect(mirror).to have_received(:assistant).with("são 14h 30")
        expect(worker).to have_received(:speak).with("são 14h 30")
      end
    end

    context "with an empty transcript (filtered upstream)" do
      it "is a no-op" do
        listener.handle_event("event" => "transcript", "text" => "")
        expect(mirror).not_to have_received(:user)
      end
    end

    context "when TTS is unavailable" do
      before do
        allow(assistant).to receive(:chat).and_yield("olá")
        allow(worker).to receive(:speak)
        listener.handle_event("event" => "ready", "tts" => "unavailable")
      end

      it "does not call worker.speak on subsequent transcripts" do
        listener.handle_event("event" => "transcript", "text" => "oi")
        expect(worker).not_to have_received(:speak)
      end
    end

    context "with an error event" do
      it "forwards a formatted error to the mirror" do
        listener.handle_event("event" => "error", "phase" => "stt", "message" => "boom")
        expect(mirror).to have_received(:error).with("stt: boom")
      end
    end

    context "with speaking_start and speaking_end events" do
      it "transitions state through speaking and back to idle" do
        listener.handle_event("event" => "speaking_start")
        expect(listener.state).to eq(:speaking)

        listener.handle_event("event" => "speaking_end", "aborted" => false)
        expect(listener.state).to eq(:idle)
      end
    end
  end
end
