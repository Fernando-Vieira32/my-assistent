require "stringio"

RSpec.describe VoiceWorker do
  subject(:worker) do
    described_class.new(
      python_bin: python_bin,
      worker_script: script,
      spawner: spawner,
      env: { "FOO" => "bar" }
    )
  end

  let(:python_bin) { "/fake/python" }
  let(:script) { "/fake/main.py" }
  let(:spawner) { class_double(Open3) }
  let(:stdin) { StringIO.new }
  let(:wait_thr) { instance_double(Process::Waiter, pid: 12_345, alive?: true) }

  before do
    allow(File).to receive(:executable?).with(python_bin).and_return(true)
    allow(File).to receive(:exist?).with(script).and_return(true)
  end

  describe "#start" do
    context "with valid python binary and worker script" do
      before do
        allow(spawner).to receive(:popen2e).and_return([stdin, StringIO.new, wait_thr])
        worker.start
      end

      it do
        expect(spawner).to have_received(:popen2e).with(
          hash_including("PYTHONUNBUFFERED" => "1", "FOO" => "bar"),
          python_bin, "-u", script,
          pgroup: true
        )
      end
    end

    context "when the python binary is missing" do
      before { allow(File).to receive(:executable?).with(python_bin).and_return(false) }

      it { expect { worker.start }.to raise_error(/Python binary not found/) }
    end

    context "when the worker script is missing" do
      before { allow(File).to receive(:exist?).with(script).and_return(false) }

      it { expect { worker.start }.to raise_error(/Worker script not found/) }
    end
  end

  describe "#each_event" do
    context "with NDJSON containing comments, blanks, and malformed lines" do
      def events_text
        <<~NDJSON
          {"event":"ready","tts":"piper"}
          # loading models

          garbage not json
          {"event":"wake","score":0.9}
        NDJSON
      end

      before do
        allow(spawner).to receive(:popen2e).and_return([stdin, StringIO.new(events_text), wait_thr])
        worker.start
      end

      it do
        collected = []
        worker.each_event { |evt| collected << evt }
        expect(collected).to eq(
          [
            { "event" => "ready", "tts" => "piper" },
            { "event" => "wake", "score" => 0.9 }
          ]
        )
      end
    end
  end

  describe "command writers" do
    before do
      allow(spawner).to receive(:popen2e).and_return([stdin, StringIO.new, wait_thr])
      worker.start
    end

    describe "#speak" do
      before { worker.speak("olá") }

      it { expect(JSON.parse(stdin.string.lines.first)).to eq("action" => "speak", "text" => "olá") }
    end

    describe "#interrupt" do
      before { worker.interrupt }

      it { expect(JSON.parse(stdin.string.lines.first)).to eq("action" => "interrupt") }
    end

    context "when the worker stdin is closed" do
      before { stdin.close }

      it { expect { worker.speak("oi") }.not_to raise_error }
    end
  end
end
