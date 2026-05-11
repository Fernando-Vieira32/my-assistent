# Base class for every tool exposed to the model.
# Single responsibility: define the contract (name, description, JSON Schema
# parameters, and a `call(**args)` entry point) and produce the Ollama-shaped
# function schema. Concrete tools live in `tools/*.rb` and subclass `Tool`.
class Tool
  EMPTY_SCHEMA = { type: "object", properties: {}, required: [] }.freeze

  class << self
    def tool_name(value = nil)
      value ? @tool_name = value : @tool_name
    end

    def tool_description(value = nil)
      value ? @tool_description = value : @tool_description
    end

    def tool_parameters(schema = nil)
      schema ? @tool_parameters = schema : (@tool_parameters || EMPTY_SCHEMA)
    end

    def to_ollama_schema
      {
        type: "function",
        function: {
          name: tool_name,
          description: tool_description,
          parameters: tool_parameters
        }
      }
    end

    def descendants
      result = []
      subclasses.each do |subclass|
        result << subclass
        result.concat(subclass.descendants)
      end
      result
    end
  end

  def call(**_args)
    raise NotImplementedError, "#{self.class} must implement #call(**args)"
  end
end
