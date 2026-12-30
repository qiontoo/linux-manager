# Synchronize interactive Bash with the same per-user policy KDE applications read.
_linux_manager_gpu_prompt() {
    local saved=$? file="${XDG_RUNTIME_DIR:-/run/user/$UID}/lm-global-gpu.env" key value
    if [[ -r "$file" ]]; then
        while IFS='=' read -r key value; do
            case "$key" in
                DRI_PRIME|__GLX_VENDOR_LIBRARY_NAME|__NV_PRIME_RENDER_OFFLOAD|__VK_LAYER_NV_optimus|VK_LOADER_DRIVERS_SELECT|LM_GLOBAL_GPU)
                    export "$key=$value" ;;
            esac
        done < "$file"
    elif [[ -n ${LM_GLOBAL_GPU:-} ]]; then
        unset DRI_PRIME __GLX_VENDOR_LIBRARY_NAME __NV_PRIME_RENDER_OFFLOAD __VK_LAYER_NV_optimus VK_LOADER_DRIVERS_SELECT LM_GLOBAL_GPU
    fi
    return "$saved"
}
if [[ ${PROMPT_COMMAND[*]-} != *"_linux_manager_gpu_prompt"* ]]; then
    PROMPT_COMMAND+=(_linux_manager_gpu_prompt)
fi
_linux_manager_gpu_prompt
