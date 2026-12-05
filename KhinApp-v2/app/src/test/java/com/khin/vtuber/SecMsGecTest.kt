package com.khin.vtuber

import org.junit.Assert.assertEquals
import org.junit.Test

/** Vectors produced by edge_tts 7.4.2 generate_sec_ms_gec_v2(). */
class SecMsGecTest {
    @Test
    fun matchesPythonEdgeTts() {
        assertEquals(
            "52BC7A17B50DFEC9-28C4394775C8751CD2F6859C030C06DB1489ACAB3B3A7651831FC26895177ED6",
            SecMsGec.generate(0.0),
        )
        assertEquals(
            "2CD23A2CA0B2595A-F3C846C370E05F9CC83ACC5F995C5F5D87A4D0F14CE8936A0F902E64099E38A2",
            SecMsGec.generate(1700000000.0),
        )
        assertEquals(
            "B538F7BBB3CD8361-E46801D7149FAB338E06D8EE425515989069F4E177D2D6E7B0E7B586BD9F1D86",
            SecMsGec.generate(1765000000.5),
        )
        assertEquals(
            "87BA61FD03766351-B4AA73BC02FAEA7C44155CAB270747DAA9325A9B095DA0AB87C78AE14A87A49A",
            SecMsGec.generate(1796200000.0),
        )
    }
}
