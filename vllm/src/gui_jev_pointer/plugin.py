def register():
    from vllm import ModelRegistry

    ModelRegistry.register_model("GuiJevPointerForPooling", "gui_jev_pointer.model:GuiJevPointerForPooling")
