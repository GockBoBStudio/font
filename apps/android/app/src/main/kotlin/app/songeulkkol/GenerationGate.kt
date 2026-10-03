package app.songeulkkol

import kotlin.coroutines.cancellation.CancellationException

/** 생성 스레드가 [GenerationGate.isCancelled]를 보고 던져 생성을 멈춘다. */
class GenerationCancelled : CancellationException("보상 없이 광고가 닫혀 생성을 취소했어요")

/**
 * AI 생성과 보상형 광고가 나란히 진행될 때 결과를 언제 넘기고 언제 버릴지 정한다(안드로이드 의존 없음).
 *
 * 결과(성공·실패 모두)는 보상이 확정된 뒤에만 [deliver]로 넘긴다. 보상 없이 광고가 닫히거나 화면이 사라지면
 * [cancel]을 한 번 부르고 그 뒤의 결과는 버린다. [isCancelled]는 생성 스레드가 읽어 중간에 그만두는 데 쓴다.
 * 모든 메서드는 메인 스레드에서 부른다([isCancelled] 읽기만 어느 스레드든 된다).
 */
class GenerationGate<T>(private val deliver: (T) -> Unit, private val cancel: () -> Unit) {
    @Volatile
    var isCancelled = false
        private set
    private var earned = false
    private var done = false
    /** 보상 전에 도착한 결과. `T`가 null을 허용해도 구분되게 상자에 담는다. */
    private var pending: Pending<T>? = null

    /** 생성이 끝났다. 보상 전이면 붙들어 둔다. */
    fun onResult(result: T) {
        if (isCancelled || done) return
        if (earned) finish(result) else pending = Pending(result)
    }

    /** 보상을 받았다. 이미 도착한 결과가 있으면 지금 넘긴다. */
    fun onEarned() {
        if (isCancelled || done) return
        earned = true
        pending?.let { finish(it.value) }
    }

    /** 광고가 닫혔다(표시 실패 포함). 보상이 없었으면 취소한다. */
    fun onAdClosed() {
        if (!earned) abort()
    }

    /** 화면이 사라졌다. 아직 넘기지 않았다면 취소한다. */
    fun onDestroy() {
        if (!done) abort()
    }

    private fun finish(result: T) {
        done = true
        pending = null
        deliver(result)
    }

    private fun abort() {
        if (isCancelled || done) return
        isCancelled = true
        pending = null
        cancel()
    }

    /** 생성 스레드가 단계 경계에서 부른다. 취소됐으면 [GenerationCancelled]를 던져 생성을 멈춘다. */
    fun throwIfCancelled() {
        if (isCancelled) throw GenerationCancelled()
    }

    private class Pending<T>(val value: T)
}
