package de.dorfspy.schulpilot

import java.util.concurrent.Executors
import java.util.concurrent.Future

/** One cache directory per app process, one cancellable task per Activity.
 * The old worker can still be verifying or deleting download.part after
 * onDestroy. Only start the next check once that worker has actually exited.
 */
internal class DirectUpdateTask {
    private companion object {
        val executor = Executors.newSingleThreadExecutor()
    }

    // Both calls come from the activity's main thread. AppUpdater coalesces
    // repeated starts while this activity already has a check in progress.
    private var pending: Future<*>? = null

    fun execute(block: Runnable) {
        pending = executor.submit(block)
    }

    fun close() {
        pending?.cancel(true)
    }
}
