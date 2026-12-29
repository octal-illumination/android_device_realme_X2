// Note: This code is purely AI-generated.
//
// x2-gesture-service — reads OPPO touchpanel screen-off gesture key codes from evdev
// (driver: drivers/input/touchscreen/oppo_touchscreen, Synaptics S3706) and re-emits
// standard Android keys through /dev/uinput so the framework can act on them.
// Gesture enable/disable nodes (/proc/touchpanel/<name>_enable) are managed by RealmeParts.

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#define MAX_FDS 64

/* Bionic's older input headers do not define the newer KEY_MEDIA_* aliases. */
#ifndef KEY_MEDIA_PLAY_PAUSE
#define KEY_MEDIA_PLAY_PAUSE 164
#endif
#ifndef KEY_MEDIA_NEXT
#define KEY_MEDIA_NEXT 163
#endif
#ifndef KEY_MEDIA_PREVIOUS
#define KEY_MEDIA_PREVIOUS 165
#endif
#define GESTURE_CIRCLE 250
#define GESTURE_TWO_SWIPE 251
#define GESTURE_UP_ARROW 252
#define GESTURE_LEFT_ARROW 253
#define GESTURE_RIGHT_ARROW 254
#define GESTURE_DOWN_ARROW 255
#define GESTURE_W 246
#define GESTURE_M 247
#define GESTURE_S 248

static int ui_fd = -1;

static void emit(int type, int code, int value) {
    struct input_event ev;
    memset(&ev, 0, sizeof(ev));
    ev.type = (unsigned short)type;
    ev.code = (unsigned short)code;
    ev.value = value;
    if (ui_fd >= 0 && write(ui_fd, &ev, sizeof(ev)) < 0)
        fprintf(stderr, "x2-gesture: write failed: %s\n", strerror(errno));
}

static void emit_syn(void) { emit(EV_SYN, SYN_REPORT, 0); }

static void tap_key(int code) {
    emit(EV_KEY, code, 1);
    emit_syn();
    emit(EV_KEY, code, 0);
    emit_syn();
}

static int open_uinput(void) {
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK);
    if (fd < 0) {
        fprintf(stderr, "x2-gesture: open /dev/uinput failed: %s\n", strerror(errno));
        return -1;
    }
    const int keys[] = {
        KEY_WAKEUP, KEY_CAMERA, KEY_MEDIA_PLAY_PAUSE, KEY_MEDIA_NEXT,
        KEY_MEDIA_PREVIOUS, KEY_VOLUMEUP, KEY_VOLUMEDOWN
    };
    if (ioctl(fd, UI_SET_EVBIT, EV_KEY) < 0 || ioctl(fd, UI_SET_EVBIT, EV_SYN) < 0) {
        close(fd);
        return -1;
    }
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++)
        ioctl(fd, UI_SET_KEYBIT, keys[i]);

    struct uinput_setup usetup;
    memset(&usetup, 0, sizeof(usetup));
    snprintf(usetup.name, UINPUT_MAX_NAME_SIZE, "x2-gesture-virtual");
    usetup.id.bustype = BUS_USB;
    usetup.id.vendor = 0x1d6b;
    usetup.id.product = 0x0101;
    if (ioctl(fd, UI_DEV_SETUP, &usetup) < 0 || ioctl(fd, UI_DEV_CREATE) < 0) {
        fprintf(stderr, "x2-gesture: uinput setup failed: %s\n", strerror(errno));
        close(fd);
        return -1;
    }
    return fd;
}

static void camera_gesture(void) {
    tap_key(KEY_WAKEUP);
    usleep(200 * 1000);
    /* PhoneWindowManager launches the secure camera on a camera-key long press. */
    emit(EV_KEY, KEY_CAMERA, 1);
    emit_syn();
    usleep(850 * 1000);
    emit(EV_KEY, KEY_CAMERA, 0);
    emit_syn();
}

static void handle_gesture(int code) {
    switch (code) {
        case GESTURE_CIRCLE: camera_gesture(); break;
        case GESTURE_W: tap_key(KEY_MEDIA_PLAY_PAUSE); break;
        case GESTURE_M: tap_key(KEY_MEDIA_NEXT); break;
        case GESTURE_S: tap_key(KEY_MEDIA_PREVIOUS); break;
        case GESTURE_TWO_SWIPE: tap_key(KEY_MEDIA_PLAY_PAUSE); break;
        case GESTURE_UP_ARROW: tap_key(KEY_VOLUMEUP); break;
        case GESTURE_DOWN_ARROW: tap_key(KEY_VOLUMEDOWN); break;
        case GESTURE_LEFT_ARROW: tap_key(KEY_MEDIA_PREVIOUS); break;
        case GESTURE_RIGHT_ARROW: tap_key(KEY_MEDIA_NEXT); break;
        case KEY_F5: tap_key(KEY_MEDIA_PREVIOUS); break;
        case KEY_F6: tap_key(KEY_VOLUMEDOWN); break;
        case KEY_F7: tap_key(KEY_MEDIA_NEXT); break;
        case KEY_F8: tap_key(KEY_VOLUMEUP); break;
        default: break;
    }
}

static int is_gesture_code(int code) {
    switch (code) {
        case GESTURE_W: case GESTURE_M: case GESTURE_S: case GESTURE_CIRCLE:
        case GESTURE_TWO_SWIPE: case GESTURE_UP_ARROW: case GESTURE_DOWN_ARROW:
        case GESTURE_LEFT_ARROW: case GESTURE_RIGHT_ARROW:
        case KEY_F5: case KEY_F6: case KEY_F7: case KEY_F8:
            return 1;
        default:
            return 0;
    }
}

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long)ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

int main(void) {
    struct pollfd pfds[MAX_FDS];
    int nfds = 0;
    int last_code = -1;
    long last_time = 0;

    ui_fd = open_uinput();
    if (ui_fd < 0)
        return 1;

    DIR *dir = opendir("/dev/input");
    if (!dir) {
        fprintf(stderr, "x2-gesture: /dev/input missing: %s\n", strerror(errno));
        return 1;
    }
    struct dirent *de;
    while ((de = readdir(dir)) != NULL && nfds < MAX_FDS) {
        if (strncmp(de->d_name, "event", 5) != 0)
            continue;
        char path[64];
        snprintf(path, sizeof(path), "/dev/input/%s", de->d_name);
        int fd = open(path, O_RDONLY | O_NONBLOCK);
        if (fd < 0)
            continue;
        char name[64] = {0};
        if (ioctl(fd, EVIOCGNAME(sizeof(name) - 1), name) >= 0 &&
            strcmp(name, "x2-gesture-virtual") == 0) {
            close(fd);
            continue;
        }
        pfds[nfds].fd = fd;
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;
    }
    closedir(dir);
    fprintf(stderr, "x2-gesture: watching %d input device(s)\n", nfds);
    if (nfds == 0)
        return 1;

    for (;;) {
        int rc = poll(pfds, (nfds_t)nfds, -1);
        if (rc < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        for (int i = 0; i < nfds; i++) {
            if (!(pfds[i].revents & POLLIN))
                continue;
            struct input_event ev;
            while (read(pfds[i].fd, &ev, sizeof(ev)) == (ssize_t)sizeof(ev)) {
                if (ev.type != EV_KEY || ev.value != 1)
                    continue;
                int code = ev.code;
                if (!is_gesture_code(code))
                    continue;
                long t = now_ms();
                if (code == last_code && t - last_time < 600)
                    continue;
                last_code = code;
                last_time = t;
                handle_gesture(code);
            }
        }
    }
    return 0;
}
