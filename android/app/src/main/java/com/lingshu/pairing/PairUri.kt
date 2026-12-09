package com.lingshu.pairing

import java.net.URLDecoder

data class PairInfo(
    val host: String,
    val port: Int,
    val invite: String
)

object PairUri {
    private const val SCHEME = "lingshu"
    private const val PATH = "pair"
    private val JSON_STRING = Regex(""""(\w+)"\s*:\s*"([^"]*)"""")
    private val JSON_NUMBER = Regex(""""(\w+)"\s*:\s*(\d+)""")

    /**
     * 解析电脑端二维码内容。
     * 支持：lingshu://pair?host=...&port=...&invite=...
     * 以及兼容 JSON：{"host":"...","port":17820,"invite":"..."}
     */
    fun parse(raw: String): PairInfo {
        val text = raw.trim()
        if (text.isEmpty()) {
            throw IllegalArgumentException("配对内容为空")
        }
        if (text.startsWith("{")) {
            val strings = JSON_STRING.findAll(text).associate { it.groupValues[1] to it.groupValues[2] }
            val numbers = JSON_NUMBER.findAll(text).associate { it.groupValues[1] to it.groupValues[2].toInt() }
            val host = strings["host"]?.trim().orEmpty()
            val invite = (strings["invite"] ?: strings["code"]).orEmpty().trim().uppercase()
            val port = numbers["port"] ?: 17820
            return validate(host, port, invite)
        }

        var normalized = text
        if (normalized.lowercase().startsWith("lingshu:pair?")) {
            normalized = "lingshu://pair?" + normalized.substringAfter("?")
        }
        if (!normalized.lowercase().startsWith("$SCHEME://")) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val withoutScheme = normalized.substring(SCHEME.length + 3)
        val qIndex = withoutScheme.indexOf('?')
        if (qIndex < 0) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val authorityAndPath = withoutScheme.substring(0, qIndex)
        val query = withoutScheme.substring(qIndex + 1)
        val target = authorityAndPath.trim('/')
        if (target != PATH) {
            throw IllegalArgumentException("不是灵枢配对二维码")
        }
        val params = parseQuery(query)
        val host = params["host"]?.trim().orEmpty()
        val invite = (params["invite"] ?: params["code"]).orEmpty().trim().uppercase()
        val port = params["port"]?.toIntOrNull() ?: 17820
        return validate(host, port, invite)
    }

    private fun parseQuery(query: String): Map<String, String> {
        val out = linkedMapOf<String, String>()
        if (query.isBlank()) return out
        for (part in query.split("&")) {
            if (part.isBlank()) continue
            val eq = part.indexOf('=')
            val key = if (eq >= 0) part.substring(0, eq) else part
            val value = if (eq >= 0) part.substring(eq + 1) else ""
            out[URLDecoder.decode(key, Charsets.UTF_8.name())] =
                URLDecoder.decode(value, Charsets.UTF_8.name())
        }
        return out
    }

    private fun validate(host: String, port: Int, invite: String): PairInfo {
        if (host.isBlank() || invite.isBlank()) {
            throw IllegalArgumentException("缺少 host 或 invite")
        }
        if (port !in 1..65535) {
            throw IllegalArgumentException("端口无效")
        }
        return PairInfo(host = host, port = port, invite = invite)
    }
}
