
mtype = { IDLE, WAITING, ACK, ERROR };

mtype phase = IDLE;
mtype previous = IDLE;

inline move_to(next_phase) {
    previous = phase;
    phase = next_phase
}

active proctype Protocol() {
    do
    :: d_step {
        phase == IDLE;
        move_to(WAITING)
    }
#ifndef GUARANTEED_RESPONSE
    :: d_step {
        phase == WAITING;
        move_to(WAITING)
    }
#endif
    :: d_step {
        phase == WAITING;
        move_to(ACK)
    }
    :: d_step {
        phase == ACK;
        move_to(IDLE)
    }
    :: d_step {
        phase == ERROR;
        move_to(ERROR)
    }
    od
}

/* Безопасность: протокол никогда не достигает состояния ошибки. */
ltl no_error { [] (phase != ERROR) }

/* Безопасность: ответ возможен только для запроса, который уже ожидал ответа. */
ltl ack_follows_request { [] (phase == ACK -> previous == WAITING) }

/* Безопасность: запрос начинается в IDLE или продолжает ожидание в WAITING. */
ltl request_starts_idle { [] (phase == WAITING -> (previous == IDLE || previous == WAITING)) }

/* Живость: каждый ожидающий запрос когда-нибудь получает ответ. */
ltl eventual_response { [] (phase == WAITING -> <> (phase == ACK)) }

/* Живость: после ответа протокол когда-нибудь готов к новому запросу. */
ltl ready_after_ack { [] (phase == ACK -> <> (phase == IDLE)) }
