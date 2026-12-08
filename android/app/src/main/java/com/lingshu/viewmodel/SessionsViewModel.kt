package com.lingshu.viewmodel

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.lingshu.api.StatusResponse
import com.lingshu.api.ThreadSummary
import com.lingshu.repository.LingshuRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class SessionsViewModel(
    private val repository: LingshuRepository
) : ViewModel() {
    
    private val _uiState = MutableStateFlow<SessionsUiState>(SessionsUiState.Loading)
    val uiState: StateFlow<SessionsUiState> = _uiState
    
    private val _status = MutableStateFlow<StatusResponse?>(null)
    val status: StateFlow<StatusResponse?> = _status
    
    fun loadSessions() {
        viewModelScope.launch {
            _uiState.value = SessionsUiState.Loading
            
            // 同时加载状态和会话列表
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
                    error.message ?: "加载失败"
                )
            }
        }
    }
    
    fun createSession(title: String = "") {
        viewModelScope.launch {
            val result = repository.createThread(title)
            result.onSuccess {
                // 重新加载列表
                loadSessions()
            }
        }
    }
}

sealed class SessionsUiState {
    object Loading : SessionsUiState()
    object Empty : SessionsUiState()
    data class Success(val threads: List<ThreadSummary>) : SessionsUiState()
    data class Error(val message: String) : SessionsUiState()
}
