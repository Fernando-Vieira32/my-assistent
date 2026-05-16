require "stringio"

RSpec.describe VoiceMirror do
  subject(:mirror) { described_class.new(output: output) }

  let(:output) { StringIO.new }

  describe "#user" do
    before { mirror.user("que horas são") }

    it { expect(output.string).to eq("🎙 você: que horas são\n") }
  end

  describe "#assistant" do
    before { mirror.assistant("são 14:32") }

    it { expect(output.string).to eq("🔊 jarvis: são 14:32\n") }
  end

  describe "#ready" do
    before do
      mirror.ready(
        "wake" => "openwakeword:hey_jarvis",
        "stt" => "faster-whisper:medium:int8:pt",
        "tts" => "piper:pt_BR-faber-medium"
      )
    end

    it { expect(output.string).to include("[voz] pronto") }
    it { expect(output.string).to include("openwakeword:hey_jarvis") }
    it { expect(output.string).to include("piper:pt_BR-faber-medium") }
  end

  describe "#error" do
    before { mirror.error("boom") }

    it { expect(output.string).to eq("[voz erro] boom\n") }
  end

  describe "#unavailable" do
    before { mirror.unavailable("piper missing") }

    it { expect(output.string).to include("voz indisponível: piper missing") }
    it { expect(output.string).to include("Modo texto ativo") }
  end
end
