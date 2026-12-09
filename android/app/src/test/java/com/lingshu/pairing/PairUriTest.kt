package com.lingshu.pairing

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class PairUriTest {
    @Test
    fun parseStandardUri() {
        val info = PairUri.parse("lingshu://pair?host=192.168.1.8&port=17820&invite=AB12CD")
        assertEquals("192.168.1.8", info.host)
        assertEquals(17820, info.port)
        assertEquals("AB12CD", info.invite)
    }

    @Test
    fun parseJson() {
        val info = PairUri.parse("""{"host":"127.0.0.1","port":17820,"invite":"zz99aa"}""")
        assertEquals("127.0.0.1", info.host)
        assertEquals("ZZ99AA", info.invite)
    }

    @Test
    fun rejectUnknown() {
        assertThrows(IllegalArgumentException::class.java) {
            PairUri.parse("https://example.com")
        }
    }
}
