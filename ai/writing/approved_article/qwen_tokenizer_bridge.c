#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "llama.h"

typedef void (*backend_init_fn)(void);
typedef struct llama_model_params (*default_params_fn)(void);
typedef struct llama_model *(*load_model_fn)(const char *, struct llama_model_params);
typedef void (*free_model_fn)(struct llama_model *);
typedef const struct llama_vocab *(*get_vocab_fn)(const struct llama_model *);
typedef int32_t (*tokenize_fn)(const struct llama_vocab *, const char *, int32_t, llama_token *, int32_t, bool, bool);

static HMODULE handle;
static free_model_fn free_model;
static get_vocab_fn get_vocab;
static tokenize_fn tokenize;

__declspec(dllexport) struct llama_model * writing_open_vocabulary(const wchar_t * library, const char * gguf) {
    if (handle == NULL) {
        handle = LoadLibraryExW(library, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
        if (handle == NULL) {
            return NULL;
        }
    }
    backend_init_fn backend_init = (backend_init_fn) GetProcAddress(handle, "llama_backend_init");
    default_params_fn default_params = (default_params_fn) GetProcAddress(handle, "llama_model_default_params");
    load_model_fn load_model = (load_model_fn) GetProcAddress(handle, "llama_model_load_from_file");
    free_model = (free_model_fn) GetProcAddress(handle, "llama_model_free");
    get_vocab = (get_vocab_fn) GetProcAddress(handle, "llama_model_get_vocab");
    tokenize = (tokenize_fn) GetProcAddress(handle, "llama_tokenize");
    if (!backend_init || !default_params || !load_model || !free_model || !get_vocab || !tokenize) {
        return NULL;
    }
    backend_init();
    ggml_backend_dev_t devices[] = { NULL };
    struct llama_model_params params = default_params();
    params.vocab_only = true;
    params.n_gpu_layers = 0;
    params.devices = devices;
    return load_model(gguf, params);
}

__declspec(dllexport) int32_t writing_tokenize(const struct llama_model * model, const char * utf8, int32_t size,
                                               llama_token * ids, int32_t capacity) {
    return tokenize(get_vocab(model), utf8, size, ids, capacity, true, true);
}

__declspec(dllexport) void writing_close_vocabulary(struct llama_model * model) {
    free_model(model);
}
