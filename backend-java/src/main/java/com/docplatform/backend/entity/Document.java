package com.docplatform.backend.entity;

import jakarta.persistence.*;
import lombok.Data;
import java.time.LocalDateTime;

@Entity
@Data
@Table(name = "documents")
public class Document {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    private String filename;
    private String contentType;
    private Long size;
    private String filePath;
    private String status;
    private LocalDateTime uploadTime;

    @PrePersist
    protected void onCreate() {
        this.uploadTime = LocalDateTime.now();
        if (this.status == null) {
            this.status = "PENDING";
        }
    }
}