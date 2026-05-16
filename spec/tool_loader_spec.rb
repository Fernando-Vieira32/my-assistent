require "tmpdir"

RSpec.describe ToolLoader do
  describe "#load" do
    context "when the directory has .rb files" do
      it do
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

          names = described_class.new(tools_dir: dir).load.map(&:tool_name)
          expect(names).to include("fixture_alpha", "fixture_beta")
        end
      end
    end

    context "when the directory has no .rb files" do
      it do
        Dir.mktmpdir do |dir|
          File.write(File.join(dir, "ignored.txt"), "not ruby")
          previous = Tool.descendants
          loaded = described_class.new(tools_dir: dir).load
          expect(loaded).to eq(previous)
        end
      end
    end
  end
end
