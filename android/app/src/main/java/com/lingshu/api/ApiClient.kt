package com.lingshu.api

import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.logging.HttpLoggingInterceptor
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.util.concurrent.TimeUnit

object ApiClient {
    
    private var currentToken: String? = null
    private var currentBaseUrl: String = "http://127.0.0.1:17820"
    private var retrofit: Retrofit? = null
    
    fun setToken(token: String?) {
        currentToken = token
        retrofit = null // 重新构建
    }
    
    fun setBaseUrl(host: String, port: Int) {
        currentBaseUrl = "http://$host:$port"
        retrofit = null // 重新构建
    }
    
    fun getApi(): LingshuApi {
        if (retrofit == null) {
            retrofit = createRetrofit()
        }
        return retrofit!!.create(LingshuApi::class.java)
    }
    
    private fun createRetrofit(): Retrofit {
        val loggingInterceptor = HttpLoggingInterceptor().apply {
            level = HttpLoggingInterceptor.Level.BODY
        }
        
        val authInterceptor = Interceptor { chain ->
            val original = chain.request()
            val builder = original.newBuilder()
            
            currentToken?.let { token ->
                builder.header("X-Lingshu-Token", token)
            }
            
            chain.proceed(builder.build())
        }
        
        val client = OkHttpClient.Builder()
            .addInterceptor(loggingInterceptor)
            .addInterceptor(authInterceptor)
            .connectTimeout(10, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS) // 长轮询需要更长超时
            .writeTimeout(10, TimeUnit.SECONDS)
            .build()
        
        return Retrofit.Builder()
            .baseUrl(currentBaseUrl)
            .client(client)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
    }
}
