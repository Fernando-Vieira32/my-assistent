RSpec.describe TurnLock do
  subject(:lock) { described_class.new }

  describe "#synchronize" do
    context "with a single thread" do
      it { expect(lock.synchronize { 42 }).to eq(42) }

      context "when nested on the same thread" do
        subject(:nested) { lock.synchronize { lock.synchronize { :nested_ok } } }

        it { expect(nested).to eq(:nested_ok) }
      end
    end

    context "with a holder thread blocking a contender" do
      let(:state) { { events: [], snapshot: nil } }

      before do
        hold_signal = Queue.new
        held_signal = Queue.new
        holder = Thread.new do
          lock.synchronize do
            state[:events] << :a_enter
            held_signal.push(:held)
            hold_signal.pop
            state[:events] << :a_exit
          end
        end
        held_signal.pop
        contender = Thread.new { lock.synchronize { state[:events] << :b_enter } }
        state[:snapshot] = state[:events].dup
        hold_signal.push(:release)
        holder.join
        contender.join
      end

      it { expect(state[:snapshot]).to eq(%i[a_enter]) }
      it { expect(state[:events]).to eq(%i[a_enter a_exit b_enter]) }
    end
  end
end
