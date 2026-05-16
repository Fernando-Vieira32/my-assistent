require "stringio"

RSpec.describe VoiceMirror do
  subject(:mirror) { described_class.new(output: output) }

  let(:output) { StringIO.new }

  describe "#user" do
    it "prints the transcript with the mic prefix" do
      mirror.user("que horas são")
      expect(output.string).to eq("🎙 você: que horas são\n")
    end
  end

  describe "#assistant" do
    it "prints the reply with the speaker prefix" do
      mirror.assistant("são 14:32")
      expect(output.string).to eq("🔊 jarvis: são 14:32\n")
    end
  end

  describe "#ready" do
    it "summarizes the engines in a single notice line" do
      mirror.ready(
        "wake" => "openwakeword:hey_jarvis",
        "stt" => "faster-whisper:medium:int8:pt",
        "tts" => "piper:pt_BR-faber-medium"
      )
      expect(output.string).to include("[voz] pronto")
      expect(output.string).to include("openwakeword:hey_jarvis")
      expect(output.string).to include("piper:pt_BR-faber-medium")
    end
  end

  describe "#error" do
    it "prefixes the message with [voz erro]" do
      mirror.error("boom")
      expect(output.string).to eq("[voz erro] boom\n")
    end
  end

  describe "#unavailable" do
    it "prints the text-only fallback notice" do
      mirror.unavailable("piper missing")
      expect(output.string).to include("voz indisponível: piper missing")
      expect(output.string).to include("Modo texto ativo")
    end
  end
end
