/* Copyright (c) 2018, The Linux Foundation. All rights reserved.
 * ... license notes ...
 */

#if !defined(_HID_TRACE_H) || defined(TRACE_HEADER_MULTI_READ)
#define _HID_TRACE_H

#undef TRACE_SYSTEM
#define TRACE_SYSTEM hid

#include <linux/tracepoint.h>

/* All TRACE_EVENT definitions go INSIDE the guard */
TRACE_EVENT(qvr_recv_sensor,
    TP_PROTO(char *buf, uint64_t timestamp, s32 len, s32 id, s32 handle),
    TP_ARGS(buf, timestamp, len, id, handle),
    TP_STRUCT__entry(
        __field(char *, buf)
        __field(uint64_t, timestamp)
        __field(s32, len)
        __field(s32, id)
        __field(s32, handle)
    ),
    TP_fast_assign(
        __entry->buf = buf;
        __entry->timestamp = timestamp;
        __entry->len = len;
        __entry->id = id;
        __entry->handle = handle;
    ),
    TP_printk("buf=%p timestamp=%llu len=%d id=%d handle=%d",
          __entry->buf, __entry->timestamp, __entry->len,
          __entry->id, __entry->handle)
);

#endif /* _HID_TRACE_H */

/* Include define_trace.h STRICTLY OUTSIDE the guard */
#undef TRACE_INCLUDE_PATH
#define TRACE_INCLUDE_PATH .
#undef TRACE_INCLUDE_FILE
#define TRACE_INCLUDE_FILE hid-trace
#include <trace/define_trace.h>
