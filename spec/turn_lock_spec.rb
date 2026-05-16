RSpec.describe TurnLock do
  subject(:lock) { described_class.new }

  describe "#synchronize" do
    it "executes the block and returns its value" do
      expect(lock.synchronize { 42 }).to eq(42)
    end

    it "is reentrant on the same thread" do
      result = lock.synchronize do
        lock.synchronize { :nested_ok }
      end
      expect(result).to eq(:nested_ok)
    end

    it "serializes critical sections between threads" do
      events = []
      hold_signal = Queue.new
      held_signal = Queue.new

      holder = Thread.new do
        lock.synchronize do
          events << :a_enter
          held_signal.push(:held)
          hold_signal.pop
          events << :a_exit
        end
      end

      held_signal.pop

      contender = Thread.new do
        lock.synchronize { events << :b_enter }
      end

      expect(events).to eq(%i[a_enter])

      hold_signal.push(:release)
      holder.join
      contender.join

      expect(events).to eq(%i[a_enter a_exit b_enter])
    end
  end
end
