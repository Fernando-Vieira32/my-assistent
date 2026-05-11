require "tmpdir"

RSpec.describe ToolLoader do
  it "requires every .rb file in the directory and returns Tool subclasses" do
    Dir.mktmpdir do |dir|
      File.write(File.join(dir, "fixture_alpha_tool.rb"), <<~RUBY)
        class FixtureAlphaTool < Tool
          tool_name "fixture_alpha"
          tool_description "alpha fixture"
          def call(**); "alpha"; end
        end
      RUBY
      File.write(File.join(dir, "fixture_beta_tool.rb"), <<~RUBY)
        class FixtureBetaTool < Tool
          tool_name "fixture_beta"
          tool_description "beta fixture"
          def call(**); "beta"; end
        end
      RUBY

      loaded = described_class.new(tools_dir: dir).load
      names = loaded.map(&:tool_name)
      expect(names).to include("fixture_alpha", "fixture_beta")
    end
  end

  it "returns an empty list when directory has no .rb files" do
    Dir.mktmpdir do |dir|
      File.write(File.join(dir, "ignored.txt"), "not ruby")
      previous = Tool.descendants
      loaded = described_class.new(tools_dir: dir).load
      expect(loaded).to eq(previous)
    end
  end
end
