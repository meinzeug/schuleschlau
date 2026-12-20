package de.dorfspy.schulpilot

import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class DirectUpdateTaskTest {
    @get:Rule val cache = TemporaryFolder()

    @Test
    fun closingAQueuedActivityOnlyCancelsItsOwnCheck() {
        val first = DirectUpdateTask()
        val abandoned = DirectUpdateTask()
        val current = DirectUpdateTask()
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        val done = CountDownLatch(1)
        val firstFinished = AtomicBoolean()
        val abandonedRan = AtomicBoolean()
        try {
            first.execute {
                started.countDown()
                firstFinished.set(release.await(5, TimeUnit.SECONDS))
            }
            assertTrue(started.await(5, TimeUnit.SECONDS))
            abandoned.execute { abandonedRan.set(true) }
            abandoned.close()
            current.execute { done.countDown() }
            release.countDown()
            assertTrue(done.await(5, TimeUnit.SECONDS))
            assertTrue(firstFinished.get())
            assertFalse(abandonedRan.get())
        } finally {
            release.countDown()
            first.close()
            abandoned.close()
            current.close()
        }
    }

    @Test
    fun recreatedActivityWaitsForInterruptedWriterToRemoveItsPartialFile() {
        val old = DirectUpdateTask()
        val replacement = DirectUpdateTask()
        val partial = File(cache.root, "download.part")
        val writing = CountDownLatch(1)
        val interrupted = CountDownLatch(1)
        val cleanup = CountDownLatch(1)
        val removed = CountDownLatch(1)
        val downloaded = CountDownLatch(1)
        try {
            old.execute {
                partial.writeText("old")
                writing.countDown()
                try {
                    cleanup.await(5, TimeUnit.SECONDS)
                } catch (_: InterruptedException) {
                    // Closing an activity cannot force a blocking read or verification to finish.
                    interrupted.countDown()
                    cleanup.await(5, TimeUnit.SECONDS)
                } finally {
                    partial.delete()
                    removed.countDown()
                }
            }
            assertTrue(writing.await(5, TimeUnit.SECONDS))
            old.close()
            assertTrue(interrupted.await(5, TimeUnit.SECONDS))
            replacement.execute {
                partial.writeText("new")
                downloaded.countDown()
            }
            assertFalse("two activities wrote the same file", downloaded.await(300, TimeUnit.MILLISECONDS))
            cleanup.countDown()
            assertTrue(removed.await(5, TimeUnit.SECONDS))
            assertTrue(downloaded.await(5, TimeUnit.SECONDS))
            assertEquals("new", partial.readText())
        } finally {
            cleanup.countDown()
            old.close()
            replacement.close()
        }
    }
}
