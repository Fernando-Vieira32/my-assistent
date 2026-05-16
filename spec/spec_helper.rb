$LOAD_PATH.unshift(File.expand_path("../lib", __dir__))

require "webmock/rspec"
WebMock.disable_net_connect!

require "tool"
require "tool_loader"
require "tool_registry"
require "conversation_history"
require "ollama_client"
require "assistant"
require "turn_lock"
require "voice_text_normalizer"
require "voice_mirror"
require "voice_worker"
require "voice_listener"
require "repl"

RSpec.configure do |config|
  config.disable_monkey_patching!
  config.expect_with :rspec do |c|
    c.syntax = :expect
  end
  config.mock_with :rspec do |c|
    c.verify_partial_doubles = true
  end
  config.order = :random
  Kernel.srand(config.seed)
end
