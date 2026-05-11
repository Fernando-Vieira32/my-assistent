require "json"

# Maps tool names to their implementation classes.
# Single responsibility: expose the list of Ollama tool schemas, and invoke
# a tool by name with arguments coming from the model. Normalizes argument
# shapes (Hash, JSON string, nil) and converts every error into a String so
# the model can read it as a regular tool result.
class ToolRegistry
  def initialize(tool_classes)
    @by_name = tool_classes.to_h { |klass| [klass.tool_name, klass] }
  end

  def schemas
    @by_name.values.map(&:to_ollama_schema)
  end

  def names
    @by_name.keys
  end

  def invoke(name, args)
    klass = @by_name[name]
    return "Error: unknown tool '#{name}'." unless klass

    klass.new.call(**normalize(args))
  rescue ArgumentError => e
    "Error: invalid arguments for '#{name}': #{e.message}"
  rescue StandardError => e
    "Error executing '#{name}': #{e.class}: #{e.message}"
  end

  private

  def normalize(args)
    hash =
      case args
      when Hash then args
      when String then parse_json(args)
      else {}
      end
    hash.transform_keys(&:to_sym)
  end

  def parse_json(str)
    return {} if str.strip.empty?

    JSON.parse(str)
  rescue JSON::ParserError
    {}
  end
end
