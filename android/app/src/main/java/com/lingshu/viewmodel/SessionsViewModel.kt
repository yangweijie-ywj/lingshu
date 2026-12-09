package com.lingshu.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.lingshu.api.ApiClient
import com.lingshu.api.StatusResponse
import com.lingshu.api.ThreadSummary
import com.lingshu.data.PreferencesManager
import com.lingshu.repository.LingshuRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.io.IOException

class SessionsViewModel(
    private val repository: LingshuRepository,
    prefsManager: PreferencesManager? = null
) : ViewModel() {
    
    private val _uiState = MutableStateFlow<SessionsUiState>(SessionsUiState.Loading)
    val uiState: StateFlow<SessionsUiState> = _uiState
    
    private val _status = MutableStateFlow<StatusResponse?>(null)
    val status: StateFlow<StatusResponse?> = _status

    private val _modelSwitchState = MutableStateFlow<ModelSwitchState>(ModelSwitchState.Idle)
    val modelSwitchState: StateFlow<ModelSwitchState> = _modelSwitchState

    init {
        // 冷启动进入会话页时，在发请求前恢复配对地址与口令
        prefsManager?.let { prefs ->
            if (prefs.isPaired) {
                ApiClient.setBaseUrl(prefs.host, prefs.port)
                ApiClient.setToken(prefs.deviceToken)
            }
        }
    }
    
    fun loadSessions() {
        viewModelScope.launch {
            _uiState.value = SessionsUiState.Loading
            
            val statusResult = repository.getStatus()
            statusResult.onSuccess { _status.value = it }
            
            val threadsResult = repository.getThreads()
            threadsResult.onSuccess { threads ->
                _uiState.value = if (threads.isEmpty()) {
                    SessionsUiState.Empty
                } else {
                    SessionsUiState.Success(threads)
                }
            }.onFailure { error ->
                _uiState.value = SessionsUiState.Error(
                    chineseError(error, "加载失败")
                )
            }
        }
    }
    
    fun createSession(title: String = "") {
        viewModelScope.launch {
            val result = repository.createThread(title)
            result.onSuccess {
                loadSessions()
            }
        }
    }

    fun setModel(model: String) {
        val trimmed = model.trim()
        if (trimmed.isEmpty()) {
            _modelSwitchState.value = ModelSwitchState.Error("模型名不能为空")
            return
        }
        viewModelScope.launch {
            _modelSwitchState.value = ModelSwitchState.Loading
            val result = repository.setModel(trimmed)
            result.onSuccess { status ->
                _status.value = status
                _modelSwitchState.value = ModelSwitchState.Success
            }.onFailure { error ->
                _modelSwitchState.value = ModelSwitchState.Error(
                    chineseError(error, "切换模型失败")
                )
            }
        }
    }

    fun clearModelSwitchState() {
        _modelSwitchState.value = ModelSwitchState.Idle
    }

    private fun chineseError(error: Throwable, fallback: String): String {
        val message = error.message?.trim().orEmpty()
        return when {
            message.isNotEmpty() && !message.startsWith("HTTP ") &&
                !message.contains("failed to connect", ignoreCase = true) &&
                !message.contains("Unable to resolve", ignoreCase = true) &&
                !message.contains("timeout", ignoreCase = true) &&
                error !is IOException -> message
            error is IOException ||
                message.contains("failed to connect", ignoreCase = true) ||
                message.contains("Unable to resolve", ignoreCase = true) ||
                message.contains("timeout", ignoreCase = true) -> "网络错误，请检查与电脑端的连接"
            message.startsWith("HTTP 401") -> "配对口令无效，请重新配对"
            message.startsWith("HTTP 400") -> message.substringAfter(": ").ifBlank { "请求无效" }
            message.isNotEmpty() -> message
            else -> fallback
        }
    }

    class Factory(
        private val repository: LingshuRepository,
        private val prefsManager: PreferencesManager
    ) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return SessionsViewModel(repository, prefsManager) as T
        }
    }
}

sealed class SessionsUiState {
    object Loading : SessionsUiState()
    object Empty : SessionsUiState()
    data class Success(val threads: List<ThreadSummary>) : SessionsUiState()
    data class Error(val message: String) : SessionsUiState()
}

sealed class ModelSwitchState {
    object Idle : ModelSwitchState()
    object Loading : ModelSwitchState()
    object Success : ModelSwitchState()
    data class Error(val message: String) : ModelSwitchState()
}
