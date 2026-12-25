package com.cubeats.student.liveupdate;

import java.math.BigInteger;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/**
 * Ed25519 signature *verification* (RFC 8032 §5.1.7, cofactorless check),
 * written against the RFC's reference code with java.math.BigInteger.
 *
 * Why not java.security: the platform "Ed25519" KeyFactory/Signature only
 * exists from Android 13 (API 33); this app supports API 24+. Verification
 * handles public data only, so constant time is not needed. Tested against
 * the RFC 8032 test vectors and against signatures made by Python's
 * `cryptography` (native-tests/android/LiveUpdateCoreTest.java).
 */
public final class Ed25519 {
    private static final BigInteger P = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19));
    private static final BigInteger Q = BigInteger.ONE.shiftLeft(252).add(new BigInteger("27742317777372353535851937790883648493"));
    private static final BigInteger D = BigInteger.valueOf(-121665).multiply(inv(BigInteger.valueOf(121666))).mod(P);
    private static final BigInteger SQRT_M1 = BigInteger.valueOf(2).modPow(P.subtract(BigInteger.ONE).shiftRight(2), P);
    private static final BigInteger[] G;

    static {
        BigInteger gy = BigInteger.valueOf(4).multiply(inv(BigInteger.valueOf(5))).mod(P);
        BigInteger gx = recoverX(gy, 0);
        G = new BigInteger[] {gx, gy, BigInteger.ONE, gx.multiply(gy).mod(P)};
    }

    private Ed25519() {}

    public static boolean verify(byte[] publicKey, byte[] message, byte[] signature) {
        if (publicKey == null || signature == null || message == null) return false;
        if (publicKey.length != 32 || signature.length != 64) return false;
        BigInteger[] a = decompress(publicKey);
        if (a == null) return false;
        byte[] rs = new byte[32];
        byte[] sBytes = new byte[32];
        System.arraycopy(signature, 0, rs, 0, 32);
        System.arraycopy(signature, 32, sBytes, 0, 32);
        BigInteger[] r = decompress(rs);
        if (r == null) return false;
        BigInteger s = littleEndian(sBytes);
        if (s.compareTo(Q) >= 0) return false;
        BigInteger h;
        try {
            MessageDigest sha512 = MessageDigest.getInstance("SHA-512");
            sha512.update(rs);
            sha512.update(publicKey);
            sha512.update(message);
            h = littleEndian(sha512.digest()).mod(Q);
        } catch (NoSuchAlgorithmException e) {
            return false;
        }
        BigInteger[] sB = mul(s, G);
        BigInteger[] hA = mul(h, a);
        return equal(sB, add(r, hA));
    }

    private static BigInteger inv(BigInteger x) {
        return x.modPow(P.subtract(BigInteger.valueOf(2)), P);
    }

    private static BigInteger littleEndian(byte[] bytes) {
        byte[] be = new byte[bytes.length];
        for (int i = 0; i < bytes.length; i++) be[i] = bytes[bytes.length - 1 - i];
        return new BigInteger(1, be);
    }

    // Extended coordinates (X, Y, Z, T), x = X/Z, y = Y/Z, x*y = T/Z.
    private static BigInteger[] add(BigInteger[] p1, BigInteger[] p2) {
        BigInteger a = p1[1].subtract(p1[0]).multiply(p2[1].subtract(p2[0])).mod(P);
        BigInteger b = p1[1].add(p1[0]).multiply(p2[1].add(p2[0])).mod(P);
        BigInteger c = BigInteger.valueOf(2).multiply(p1[3]).multiply(p2[3]).multiply(D).mod(P);
        BigInteger d = BigInteger.valueOf(2).multiply(p1[2]).multiply(p2[2]).mod(P);
        BigInteger e = b.subtract(a);
        BigInteger f = d.subtract(c);
        BigInteger g = d.add(c);
        BigInteger h = b.add(a);
        return new BigInteger[] {e.multiply(f).mod(P), g.multiply(h).mod(P), f.multiply(g).mod(P), e.multiply(h).mod(P)};
    }

    private static BigInteger[] mul(BigInteger scalar, BigInteger[] point) {
        BigInteger[] q = new BigInteger[] {BigInteger.ZERO, BigInteger.ONE, BigInteger.ONE, BigInteger.ZERO};
        BigInteger[] p = point;
        BigInteger s = scalar;
        while (s.signum() > 0) {
            if (s.testBit(0)) q = add(q, p);
            p = add(p, p);
            s = s.shiftRight(1);
        }
        return q;
    }

    private static boolean equal(BigInteger[] p1, BigInteger[] p2) {
        if (p1[0].multiply(p2[2]).subtract(p2[0].multiply(p1[2])).mod(P).signum() != 0) return false;
        return p1[1].multiply(p2[2]).subtract(p2[1].multiply(p1[2])).mod(P).signum() == 0;
    }

    private static BigInteger recoverX(BigInteger y, int sign) {
        if (y.compareTo(P) >= 0) return null;
        BigInteger y2 = y.multiply(y);
        BigInteger x2 = y2.subtract(BigInteger.ONE).multiply(inv(D.multiply(y2).add(BigInteger.ONE))).mod(P);
        if (x2.signum() == 0) return sign == 1 ? null : BigInteger.ZERO;
        BigInteger x = x2.modPow(P.add(BigInteger.valueOf(3)).shiftRight(3), P);
        if (x.multiply(x).subtract(x2).mod(P).signum() != 0) x = x.multiply(SQRT_M1).mod(P);
        if (x.multiply(x).subtract(x2).mod(P).signum() != 0) return null;
        if ((x.testBit(0) ? 1 : 0) != sign) x = P.subtract(x);
        return x;
    }

    private static BigInteger[] decompress(byte[] bytes) {
        BigInteger y = littleEndian(bytes);
        int sign = y.testBit(255) ? 1 : 0;
        y = y.clearBit(255);
        BigInteger x = recoverX(y, sign);
        if (x == null) return null;
        return new BigInteger[] {x, y, BigInteger.ONE, x.multiply(y).mod(P)};
    }
}
