package com.docplatform.backend.entity;

import jakarta.persistence.*;
import lombok.Data;

import java.time.Instant;
import java.time.LocalDateTime;

@Entity
@Data
@Table(name = "documents", uniqueConstraints = @UniqueConstraint(
        name = "uk_documents_content_hash", columnNames = "content_hash"))
public class Document {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    // The name the user uploaded, for display only
    private String filename;
    private String contentType;
    private Long size;
    // Name of the stored file inside the upload folder
    private String filePath;
    private String status;
    private LocalDateTime uploadTime;

    // SHA-256 of the file bytes (hex). Unique, so the same content is only indexed once.
    @Column(name = "content_hash", length = 64)
    private String contentHash;

    // Last status change, set by the backend and the worker. The sweeper uses it
    // to find documents stuck in PENDING or PROCESSING.
    private Instant updatedAt;

    // Tries started so far, counted by the worker (a try that crashed counts too)
    private Integer attempts;

    // Why the last try failed, written by the worker in words safe to show the user
    @Column(length = 500)
    private String lastError;

    @PrePersist
    protected void onCreate() {
        this.uploadTime = LocalDateTime.now();
        this.updatedAt = Instant.now();
        if (this.attempts == null) {
            this.attempts = 0;
        }
        if (this.status == null) {
            this.status = "PENDING";
        }
    }
}
