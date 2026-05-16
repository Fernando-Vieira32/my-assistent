require "rspec/core/rake_task"
require "rubocop/rake_task"

RSpec::Core::RakeTask.new(:spec)
RuboCop::RakeTask.new(:rubocop)

PYTEST_BIN = File.expand_path("voice_worker/venv/bin/pytest", __dir__).freeze

desc "Run Python tests for voice_worker (skipped if pytest is not installed)"
task :pytest do
  unless File.executable?(PYTEST_BIN)
    warn "[pytest] skipped — install with: voice_worker/venv/bin/pip install -r voice_worker/requirements-dev.txt"
    next
  end

  Dir.chdir("voice_worker") { sh "venv/bin/pytest" }
end

task default: %i[rubocop spec pytest]
