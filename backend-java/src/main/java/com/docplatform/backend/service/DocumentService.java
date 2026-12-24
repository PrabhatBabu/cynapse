package com.docplatform.backend.service;

import com.docplatform.backend.entity.Document;
import com.docplatform.backend.repository.DocumentRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Locale;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;

@Service
public class DocumentService {

    private static final Logger log = LoggerFactory.getLogger(DocumentService.class);
    private static final Pattern SAFE_EXTENSION = Pattern.compile("[a-z0-9]{1,10}");
    private static final int MAX_FILENAME_LENGTH = 255;

    @Autowired
    private DocumentRepository documentRepository;

    @Autowired
    private DocumentPublisher publisher;

    private final String UPLOAD_DIR = "uploads/";

    public enum RetryResult { QUEUED, NOT_FAILED, NOT_FOUND }

    public Optional<Document> getDocument(Long id) {
        return documentRepository.findById(id);
    }

    // Only a FAILED document can be retried. The check and the status change are
    // one conditional update, so a double click queues it only once.
    public RetryResult retryDocument(Long id) {
        if (requeueIfFailed(id)) {
            return RetryResult.QUEUED;
        }
        return documentRepository.existsById(id) ? RetryResult.NOT_FAILED : RetryResult.NOT_FOUND;
    }

    // FAILED -> PENDING with attempts and last_error reset, then queued
    private boolean requeueIfFailed(Long id) {
        if (documentRepository.requeueIfFailed(id, Instant.now()) != 1) {
            return false;
        }
        log.info("Document {} queued again after failing", id);
        publisher.publish(id);
        return true;
    }

    public Document uploadFile(MultipartFile file) throws IOException {
        byte[] bytes = file.getBytes();
        String contentHash = sha256(bytes);

        Optional<Document> existing = documentRepository.findByContentHash(contentHash);
        if (existing.isPresent()) {
            return reuseExisting(existing.get());
        }

        // Stored under a random name: uploads with the same name can't overwrite
        // each other, and the user's filename never becomes part of a path
        String displayName = displayName(file.getOriginalFilename());
        String storedName = UUID.randomUUID() + extension(displayName);
        Path directory = Paths.get(UPLOAD_DIR);
        Files.createDirectories(directory);
        Path path = directory.resolve(storedName);
        // Written before the row exists, so a worker never sees a row without its file
        Files.write(path, bytes);

        Document doc = new Document();
        doc.setFilename(displayName);
        doc.setContentType(file.getContentType());
        doc.setSize(file.getSize());
        doc.setFilePath(storedName);
        doc.setContentHash(contentHash);
        doc.setStatus("PENDING");

        Document savedDoc;
        try {
            savedDoc = documentRepository.saveAndFlush(doc);
        } catch (DataIntegrityViolationException e) {
            // The same content was uploaded at the same moment and the other request won
            Files.deleteIfExists(path);
            return documentRepository.findByContentHash(contentHash)
                    .map(this::reuseExisting)
                    .orElseThrow(() -> e);
        } catch (RuntimeException e) {
            Files.deleteIfExists(path);
            throw e;
        }
        log.info("Saved document {} as {}", savedDoc.getId(), path.toAbsolutePath());

        publisher.publish(savedDoc.getId());
        return savedDoc;
    }

    // Same content was uploaded before: never index it twice. A FAILED one is
    // queued again, the same as pressing Retry.
    private Document reuseExisting(Document doc) {
        log.info("Upload has the same content as document {} ({}), reusing it", doc.getId(), doc.getStatus());
        if ("FAILED".equals(doc.getStatus()) && requeueIfFailed(doc.getId())) {
            return documentRepository.findById(doc.getId()).orElse(doc);
        }
        return doc;
    }

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 is not available", e);
        }
    }

    // Keeps only the last part of the name, without any folders
    private static String displayName(String originalFilename) {
        String name = originalFilename == null ? "" : originalFilename;
        name = name.substring(Math.max(name.lastIndexOf('/'), name.lastIndexOf('\\')) + 1).strip();
        if (name.isEmpty()) {
            name = "upload";
        }
        return name.length() > MAX_FILENAME_LENGTH ? name.substring(0, MAX_FILENAME_LENGTH) : name;
    }

    // ".pdf" for "Report.PDF". The worker picks the file reader by it.
    private static String extension(String filename) {
        int dot = filename.lastIndexOf('.');
        if (dot < 0) {
            return "";
        }
        String ext = filename.substring(dot + 1).toLowerCase(Locale.ROOT);
        return SAFE_EXTENSION.matcher(ext).matches() ? "." + ext : "";
    }
}
