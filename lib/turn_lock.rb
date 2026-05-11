require "monitor"

# Reentrant lock that serializes conversation turns across channels.
# Single responsibility: ensure only one turn (text REPL or voice listener)
# interacts with the Assistant + ConversationHistory at any moment.
# Reentrant so a thread that already holds the lock can call `synchronize`
# again without deadlocking — useful when one turn touches the lock at
# multiple layers (e.g. Assistant#chat tool-calling loop pushes history
# entries within a turn that is already inside `synchronize`).
class TurnLock
  def initialize
    @monitor = Monitor.new
  end

  def synchronize(&)
    @monitor.synchronize(&)
  end
end
