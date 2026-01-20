package com.docplatform.backend.repository;

import com.docplatform.backend.entity.Document;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

@Repository
public interface DocumentRepository extends JpaRepository<Document, Long> {
    // Methods like .save(), .findById(), .findAll()
}