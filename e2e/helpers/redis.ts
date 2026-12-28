import { Socket } from 'node:net';

/** What Redis answers: a status, a number, a string, nothing or a list. */
type Reply = string | number | null | Reply[];

/** The key patterns of the backend's rate limits (services/rate_limit.py). */
const RATE_LIMIT_KEYS = [
    'otp:*',
    'invite:*',
    'export:*',
    'demo:build:*',
    'sms:g:*',
];

/** Write one command in the Redis protocol (RESP). */
function encode(args: string[]): string {
    return `*${args.length}\r\n${args
        .map((arg) => `$${Buffer.byteLength(arg)}\r\n${arg}\r\n`)
        .join('')}`;
}

/** Read one reply at `offset`: the reply and where the next one starts, or
 *  null while the reply has not fully arrived. */
function parse(buffer: Buffer, offset: number): [Reply, number] | null {
    const end = buffer.indexOf('\r\n', offset);
    if (end < 0) return null;
    const line = buffer.toString('utf8', offset + 1, end);
    const next = end + 2;
    switch (String.fromCharCode(buffer[offset])) {
        case '+':
            return [line, next];
        case '-':
            throw new Error(`Redis refused a command: ${line}`);
        case ':':
            return [Number(line), next];
        case '$': {
            const length = Number(line);
            if (length < 0) return [null, next];
            if (buffer.length < next + length + 2) return null;
            return [
                buffer.toString('utf8', next, next + length),
                next + length + 2,
            ];
        }
        case '*': {
            const items: Reply[] = [];
            let position = next;
            for (let i = 0; i < Number(line); i++) {
                const item = parse(buffer, position);
                if (!item) return null;
                items.push(item[0]);
                position = item[1];
            }
            return [items, position];
        }
        default:
            throw new Error(`Unexpected reply from Redis: ${line}`);
    }
}

/** Send commands to the Redis on `port` and return their replies, in order. */
function send(port: number, commands: string[][]): Promise<Reply[]> {
    return new Promise((resolve, reject) => {
        const socket = new Socket();
        let buffer = Buffer.alloc(0);
        socket.setTimeout(5_000, () =>
            socket.destroy(new Error(`Redis on port ${port} did not answer`)),
        );
        socket.once('error', reject);
        socket.on('data', (chunk: Buffer) => {
            buffer = Buffer.concat([buffer, chunk]);
            try {
                const replies: Reply[] = [];
                let position = 0;
                while (replies.length < commands.length) {
                    const reply = parse(buffer, position);
                    if (!reply) return;
                    replies.push(reply[0]);
                    position = reply[1];
                }
                socket.end();
                resolve(replies);
            } catch (error) {
                socket.destroy();
                reject(error);
            }
        });
        socket.connect(port, '127.0.0.1', () =>
            socket.write(commands.map(encode).join('')),
        );
    });
}

/**
 * Forget the counts behind the backend's rate limits, so that each scenario
 * starts with its whole allowance.
 *
 * The worker's Redis outlives the scenarios, and every scenario logs in from
 * the same address as the same seeded accounts. Sessions stay: the stored
 * logins of the worker live there too.
 */
export async function forgetRateLimits(port: number): Promise<void> {
    const found = await send(
        port,
        RATE_LIMIT_KEYS.map((pattern) => ['KEYS', pattern]),
    );
    const keys = found
        .flat()
        .filter((key): key is string => typeof key === 'string');
    if (keys.length > 0) await send(port, [['DEL', ...keys]]);
}
